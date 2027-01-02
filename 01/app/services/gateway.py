from __future__ import annotations

import asyncio
import codecs
import json
import logging
import random
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import Request

from app.config import GatewayConfig, RouteTarget
from app.core.errors import GatewayError, StructuredOutputError, UpstreamError, error_payload
from app.schemas import PromptReference
from app.services.adapters import (
    ApiProtocol,
    StreamTracker,
    build_upstream_body,
    chat_payload_from_responses,
    extract_text,
    protocol_for_route,
    upstream_path,
)
from app.services.prompts import PromptRepository
from app.services.router import ModelRouter
from app.services.structured import (
    check_schema_valid,
    repair_instruction,
    spec_from_request,
    validate_response,
    write_validated_content,
)
from app.services.upstream import UpstreamClient
from app.services.usage import (
    UsageEvent,
    UsageRepository,
    UsageStatus,
    add_token_usage,
    set_token_usage,
    usage_from_payload,
)

logger = logging.getLogger(__name__)


class GatewayService:
    def __init__(
        self,
        config: GatewayConfig,
        router: ModelRouter,
        upstream: UpstreamClient,
        prompts: PromptRepository,
        usage: UsageRepository,
    ) -> None:
        self.config = config
        self.router = router
        self.upstream = upstream
        self.prompts = prompts
        self.usage = usage

    async def prepare_body(
        self,
        api: str,
        raw_body: dict[str, Any],
        prompt_ref: PromptReference | None,
    ) -> tuple[dict[str, Any], tuple[str | None, int | None]]:
        body = dict(raw_body)
        body.pop("gateway_prompt", None)
        if prompt_ref is None:
            return body, (None, None)
        prompt, rendered = await self.prompts.render(prompt_ref.id, prompt_ref.variables, prompt_ref.version)
        if api == ApiProtocol.CHAT.value:
            message = {"role": prompt.role, "content": rendered}
            messages = list(body.get("messages", []))
            if prompt_ref.position == "prepend":
                messages.insert(0, message)
            else:
                messages.append(message)
            body["messages"] = messages
        else:
            existing = body.get("instructions")
            body["instructions"] = f"{rendered}\n\n{existing}" if existing else rendered
        return body, (prompt.id, prompt.version)

    async def call_json(
        self,
        api: str,
        body: dict[str, Any],
        identity: str,
        prompt_meta: tuple[str | None, int | None],
    ) -> tuple[dict[str, Any], str]:
        request_id = f"req_{uuid.uuid4().hex}"
        started = time.perf_counter()
        requested_model = str(body["model"])
        entry_protocol = ApiProtocol(api)
        event = UsageEvent(
            request_id=request_id,
            api_key_hash=identity,
            endpoint="/v1/chat/completions" if api == ApiProtocol.CHAT.value else "/v1/responses",
            requested_model=requested_model,
            prompt_id=prompt_meta[0],
            prompt_version=prompt_meta[1],
        )
        last_error: GatewayError | None = None
        structured_attempt = 0
        try:
            raw_ref = body.get("gateway_prompt")
            prompt_ref = PromptReference.model_validate(raw_ref) if isinstance(raw_ref, dict) else None
            if prompt_ref is not None:
                event.prompt_id = prompt_ref.id
                event.prompt_version = prompt_ref.version
            working_body, rendered_meta = await self.prepare_body(api, body, prompt_ref)
            if event.prompt_id is None and rendered_meta[0] is not None:
                event.prompt_id, event.prompt_version = rendered_meta
            elif event.prompt_version is None and rendered_meta[1] is not None:
                event.prompt_version = rendered_meta[1]

            spec = spec_from_request(api, working_body)
            check_schema_valid(spec)

            while True:
                exit_payload: dict[str, Any] | None = None
                selected: RouteTarget | None = None
                candidates = self.router.candidates(requested_model, api)
                for route_index, target in enumerate(candidates):
                    protocol = protocol_for_route(target, entry_protocol)
                    upstream_body = build_upstream_body(protocol, working_body, target.model, stream=False)
                    for attempt in range(self.config.retry.max_attempts_per_route):
                        try:
                            result = await self.upstream.request_json(
                                target.provider,
                                upstream_path(protocol),
                                upstream_body,
                                request_id,
                            )
                            self.router.record_success(target.provider)
                            add_token_usage(event, usage_from_payload(result))
                            exit_payload = (
                                result
                                if protocol is entry_protocol
                                else chat_payload_from_responses(result, target.model)
                            )
                            break
                        except UpstreamError as exc:
                            last_error = exc
                            self.router.record_failure(target.provider)
                            if not exc.retryable or attempt + 1 >= self.config.retry.max_attempts_per_route:
                                break
                            event.retries += 1
                            await self._backoff(attempt)
                    if exit_payload is not None:
                        event.fallbacks = route_index
                        selected = target
                        break
                if exit_payload is None or selected is None:
                    raise last_error or GatewayError("All upstream routes failed", status_code=502)

                event.provider = selected.provider
                event.upstream_model = selected.model
                if spec is None:
                    return exit_payload, request_id
                try:
                    normalized = validate_response(api, exit_payload, spec)
                except StructuredOutputError as exc:
                    if structured_attempt >= self.config.structured_output_retries:
                        raise
                    structured_attempt += 1
                    event.retries += 1
                    working_body = self._body_with_repair(
                        api, working_body, exit_payload, repair_instruction(exc, spec.schema)
                    )
                    continue
                write_validated_content(api, exit_payload, normalized)
                return exit_payload, request_id
        except GatewayError as exc:
            event.status = UsageStatus.ERROR
            event.status_code = exc.status_code
            event.error_type = exc.error_type
            event.error_message = exc.message
            raise
        finally:
            self._finalize_event(event, started)
            await self._record_usage_safely(event)

    async def stream(
        self,
        api: str,
        body: dict[str, Any],
        identity: str,
        prompt_meta: tuple[str | None, int | None],
        client_request: Request,
    ) -> tuple[AsyncIterator[bytes], str]:
        request_id = f"req_{uuid.uuid4().hex}"
        started = time.perf_counter()
        requested_model = str(body["model"])
        entry_protocol = ApiProtocol(api)
        event = UsageEvent(
            request_id=request_id,
            api_key_hash=identity,
            endpoint="/v1/chat/completions" if api == ApiProtocol.CHAT.value else "/v1/responses",
            requested_model=requested_model,
            stream=True,
            prompt_id=prompt_meta[0],
            prompt_version=prompt_meta[1],
        )
        try:
            raw_ref = body.get("gateway_prompt")
            prompt_ref = PromptReference.model_validate(raw_ref) if isinstance(raw_ref, dict) else None
            if prompt_ref is not None:
                event.prompt_id = prompt_ref.id
                event.prompt_version = prompt_ref.version
            prepared, rendered_meta = await self.prepare_body(api, body, prompt_ref)
            if event.prompt_id is None and rendered_meta[0] is not None:
                event.prompt_id, event.prompt_version = rendered_meta
            elif event.prompt_version is None and rendered_meta[1] is not None:
                event.prompt_version = rendered_meta[1]
            check_schema_valid(spec_from_request(api, prepared))
        except GatewayError as exc:
            event.status = UsageStatus.ERROR
            event.status_code = exc.status_code
            event.error_type = exc.error_type
            event.error_message = exc.message
            event.latency_ms = round((time.perf_counter() - started) * 1000, 3)
            await self._record_usage_safely(event)
            raise

        async def generate() -> AsyncIterator[bytes]:
            emitted = False
            completed = False
            last_error: GatewayError | None = None
            checkpoint_content = ""
            last_checkpoint_flush = time.perf_counter()
            try:
                candidates = self.router.candidates(requested_model, api)
                for route_index, target in enumerate(candidates):
                    protocol = protocol_for_route(target, entry_protocol)
                    upstream_body = build_upstream_body(protocol, prepared, target.model, stream=True)
                    for attempt in range(self.config.retry.max_attempts_per_route):
                        opened = None
                        tracker = StreamTracker(protocol)
                        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
                        parse_buffer = ""
                        done_sent = False
                        try:
                            opened = await self.upstream.open_stream(
                                target.provider,
                                upstream_path(protocol),
                                upstream_body,
                                request_id,
                            )
                            event.provider = target.provider
                            event.upstream_model = target.model
                            event.fallbacks = route_index
                            async for chunk in opened.response.aiter_bytes():
                                if await client_request.is_disconnected():
                                    event.status = UsageStatus.CANCELLED
                                    event.status_code = 499
                                    return
                                parse_buffer += decoder.decode(chunk)
                                parse_buffer, delta, events = tracker.feed(parse_buffer)
                                if delta and event.first_token_ms is None:
                                    event.first_token_ms = round((time.perf_counter() - started) * 1000, 3)
                                if self.config.stream_checkpoint.enabled and delta:
                                    checkpoint_content = (checkpoint_content + delta)[
                                        -self.config.stream_checkpoint.max_chars :
                                    ]
                                    now = time.perf_counter()
                                    if (
                                        now - last_checkpoint_flush
                                        >= self.config.stream_checkpoint.flush_interval_seconds
                                    ):
                                        await self._save_checkpoint_safely(
                                            request_id,
                                            api,
                                            requested_model,
                                            "streaming",
                                            checkpoint_content,
                                        )
                                        last_checkpoint_flush = now
                                if protocol is entry_protocol:
                                    if tracker.saw_done_token:
                                        done_sent = True
                                    if chunk:
                                        emitted = True
                                        yield chunk
                                else:
                                    out_chunks, finished = tracker.outgoing_chat_events(events, target.model)
                                    for out_chunk in out_chunks:
                                        emitted = True
                                        yield out_chunk
                                    if finished:
                                        done_sent = True

                            set_token_usage(event, tracker.usage)
                            if tracker.failed or tracker.incomplete:
                                last_error = GatewayError(
                                    tracker.error_message or "Upstream stream ended incomplete",
                                    status_code=502,
                                    error_type="stream_error",
                                    code="stream_failed" if tracker.failed else "stream_incomplete",
                                )
                                self._mark_event_error(event, last_error)
                                self.router.record_failure(target.provider)
                                yield self._sse_error(last_error)
                                if not done_sent:
                                    yield b"data: [DONE]\n\n"
                                return
                            if not tracker.saw_terminal:
                                last_error = GatewayError(
                                    "Stream ended without a terminal event",
                                    status_code=502,
                                    error_type="stream_error",
                                    code="missing_terminal_event",
                                )
                                self._mark_event_error(event, last_error)
                                self.router.record_failure(target.provider)
                                yield self._sse_error(last_error)
                                if not done_sent:
                                    yield b"data: [DONE]\n\n"
                                return
                            self.router.record_success(target.provider)
                            completed = True
                            if protocol is not entry_protocol and not done_sent:
                                yield b"data: [DONE]\n\n"
                            return
                        except (UpstreamError, httpx.HTTPError) as exc:
                            if isinstance(exc, UpstreamError):
                                upstream_error = exc
                            else:
                                upstream_error = UpstreamError(
                                    f"{target.provider}: stream interrupted: {type(exc).__name__}",
                                    retryable=not emitted,
                                )
                            last_error = upstream_error
                            self.router.record_failure(target.provider)
                            if emitted:
                                self._mark_event_error(event, upstream_error, error_type="stream_error")
                                yield self._sse_error(upstream_error)
                                yield b"data: [DONE]\n\n"
                                return
                            if (
                                not upstream_error.retryable
                                or attempt + 1 >= self.config.retry.max_attempts_per_route
                            ):
                                break
                            event.retries += 1
                            await self._backoff(attempt)
                        finally:
                            if opened is not None:
                                await opened.response.aclose()
                error = last_error or GatewayError("All upstream routes failed", status_code=502)
                self._mark_event_error(event, error)
                yield self._sse_error(error)
                yield b"data: [DONE]\n\n"
            except asyncio.CancelledError:
                event.status = UsageStatus.CANCELLED
                event.status_code = 499
                raise
            except GatewayError as exc:
                self._mark_event_error(event, exc)
                yield self._sse_error(exc)
                yield b"data: [DONE]\n\n"
            finally:
                if completed:
                    event.status = UsageStatus.SUCCESS
                    event.status_code = 200
                self._finalize_event(event, started)
                if self.config.stream_checkpoint.enabled:
                    await self._save_checkpoint_safely(
                        request_id,
                        api,
                        requested_model,
                        event.status.value,
                        checkpoint_content,
                    )
                await self._record_usage_safely(event)

        return generate(), request_id

    def _finalize_event(self, event: UsageEvent, started: float) -> None:
        event.latency_ms = round((time.perf_counter() - started) * 1000, 3)
        if event.upstream_model and event.input_tokens is not None and event.output_tokens is not None:
            event.cost_usd = self.usage.calculate_cost(
                event.upstream_model, event.input_tokens, event.output_tokens, event.cached_tokens
            )

    @staticmethod
    def _mark_event_error(event: UsageEvent, error: GatewayError, error_type: str | None = None) -> None:
        event.status = UsageStatus.ERROR
        event.status_code = error.status_code
        event.error_type = error_type or error.error_type
        event.error_message = error.message

    async def _backoff(self, attempt: int) -> None:
        base = self.config.retry.base_delay_seconds * (2**attempt)
        delay = base * random.uniform(0.75, 1.25)
        await asyncio.sleep(min(delay, self.config.retry.max_delay_seconds))

    async def _record_usage_safely(self, event: UsageEvent) -> None:
        try:
            await self.usage.record(event)
        except Exception:
            logger.exception("Failed to persist usage event %s", event.request_id)

    async def _save_checkpoint_safely(
        self,
        request_id: str,
        api: str,
        model: str,
        status: str,
        content: str,
    ) -> None:
        try:
            await self.usage.save_checkpoint(request_id, api, model, status, content)
        except Exception:
            logger.exception("Failed to persist stream checkpoint %s", request_id)

    @staticmethod
    def _body_with_repair(
        api: str, body: dict[str, Any], response: dict[str, Any], instruction: str
    ) -> dict[str, Any]:
        repaired = dict(body)
        previous = extract_text(ApiProtocol(api), response)
        extra_messages = ([{"role": "assistant", "content": previous}] if previous else []) + [
            {"role": "user", "content": instruction}
        ]
        if api == ApiProtocol.CHAT.value:
            repaired["messages"] = [*body.get("messages", []), *extra_messages]
        else:
            original = body.get("input", "")
            items = list(original) if isinstance(original, list) else [{"role": "user", "content": original}]
            repaired["input"] = [*items, *extra_messages]
        return repaired

    @staticmethod
    def _collect_stream_data(buffer: str, event: UsageEvent) -> tuple[str, str]:
        tracker = StreamTracker(ApiProtocol.CHAT)
        remaining, delta, _ = tracker.feed(buffer)
        set_token_usage(event, tracker.usage)
        return remaining, delta

    @staticmethod
    def _sse_error(error: GatewayError) -> bytes:
        return f"data: {json.dumps(error_payload(error), ensure_ascii=False)}\n\n".encode()
