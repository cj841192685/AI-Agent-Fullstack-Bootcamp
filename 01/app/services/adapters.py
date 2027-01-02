"""上游协议适配：把统一请求映射为 Chat Completions 或 Responses 请求，并统一响应与流式事件。"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from app.config import RouteTarget
from app.services.usage import TokenUsage, merge_token_usage, usage_from_payload


class ApiProtocol(str, Enum):
    CHAT = "chat"
    RESPONSES = "responses"


def protocol_for_route(route: RouteTarget, entry_protocol: ApiProtocol) -> ApiProtocol:
    if route.api == "both":
        return entry_protocol
    return ApiProtocol(route.api)


def upstream_path(protocol: ApiProtocol) -> str:
    if protocol is ApiProtocol.RESPONSES:
        return "/v1/responses"
    return "/v1/chat/completions"


def build_upstream_body(
    protocol: ApiProtocol,
    body: dict[str, Any],
    model: str,
    *,
    stream: bool,
) -> dict[str, Any]:
    if protocol is ApiProtocol.RESPONSES and "messages" in body:
        instructions: list[str] = []
        input_items: list[dict[str, Any]] = []
        for message in body.get("messages", []):
            role = message.get("role")
            content = message.get("content")
            if role in ("system", "developer") and isinstance(content, str):
                instructions.append(content)
            else:
                input_items.append({"role": role, "content": content})
        upstream: dict[str, Any] = {
            "model": model,
            "input": input_items if input_items else "",
            "stream": stream,
        }
        if instructions:
            upstream["instructions"] = "\n\n".join(instructions)
        max_output = body.get("max_tokens") or body.get("max_completion_tokens")
        if max_output is not None:
            upstream["max_output_tokens"] = max_output
        for key in ("temperature", "top_p"):
            if body.get(key) is not None:
                upstream[key] = body[key]
        text_format = _responses_text_format(body.get("response_format"))
        if text_format is not None:
            upstream["text"] = {"format": text_format}
        return upstream
    return {**body, "model": model, "stream": stream}


def _responses_text_format(response_format: dict[str, Any] | None) -> dict[str, Any] | None:
    if not response_format:
        return None
    kind = response_format.get("type")
    if kind == "json_object":
        return {"type": "json_object"}
    if kind == "json_schema":
        spec = response_format.get("json_schema") or {}
        result: dict[str, Any] = {
            "type": "json_schema",
            "name": spec.get("name") or "response",
            "schema": spec.get("schema"),
        }
        if spec.get("strict") is not None:
            result["strict"] = spec["strict"]
        return result
    return None


def extract_text(protocol: ApiProtocol, payload: dict[str, Any]) -> str:
    parts: list[str] = []
    if protocol is ApiProtocol.CHAT:
        for choice in payload.get("choices") or []:
            content = (choice.get("message") or {}).get("content")
            if isinstance(content, str):
                parts.append(content)
        return "".join(parts)
    output_text = payload.get("output_text")
    if isinstance(output_text, str) and output_text:
        parts.append(output_text)
    else:
        for item in payload.get("output") or []:
            for piece in item.get("content") or []:
                if piece.get("type") in ("output_text", "text") and isinstance(piece.get("text"), str):
                    parts.append(piece["text"])
    return "".join(parts)


def chat_payload_from_responses(payload: dict[str, Any], model: str) -> dict[str, Any]:
    usage = usage_from_payload(payload)
    created = payload.get("created_at")
    result: dict[str, Any] = {
        "id": payload.get("id") or f"chatcmpl_{int(time.time())}",
        "object": "chat.completion",
        "created": int(created) if isinstance(created, (int, float)) else int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": extract_text(ApiProtocol.RESPONSES, payload)},
                "finish_reason": "length" if payload.get("status") == "incomplete" else "stop",
            }
        ],
        "usage": chat_usage_dict(usage),
    }
    return result


def chat_usage_dict(usage: TokenUsage) -> dict[str, Any]:
    result: dict[str, Any] = {}
    if usage.input_tokens is not None:
        result["prompt_tokens"] = usage.input_tokens
    if usage.output_tokens is not None:
        result["completion_tokens"] = usage.output_tokens
    if usage.input_tokens is not None and usage.output_tokens is not None:
        result["total_tokens"] = usage.input_tokens + usage.output_tokens
    if usage.cached_tokens is not None:
        result["prompt_tokens_details"] = {"cached_tokens": usage.cached_tokens}
    if usage.reasoning_tokens is not None:
        result["completion_tokens_details"] = {"reasoning_tokens": usage.reasoning_tokens}
    return result


def chat_stream_chunk(
    chunk_id: str,
    model: str,
    delta: dict[str, Any],
    finish_reason: str | None = None,
    usage: TokenUsage | None = None,
) -> bytes:
    choice: dict[str, Any] = {"index": 0, "delta": delta}
    if finish_reason is not None:
        choice["finish_reason"] = finish_reason
    payload: dict[str, Any] = {
        "id": chunk_id,
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
        "choices": [choice],
    }
    if usage is not None:
        payload["usage"] = chat_usage_dict(usage)
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode()


@dataclass
class StreamTracker:
    upstream: ApiProtocol
    saw_terminal: bool = False
    saw_done_token: bool = False
    failed: bool = False
    incomplete: bool = False
    error_message: str | None = None
    response_id: str = "chatcmpl_stream"
    usage: TokenUsage = field(default_factory=lambda: TokenUsage(None, None, None, None))

    def feed(self, buffer: str) -> tuple[str, str, list[dict[str, Any] | None]]:
        buffer = buffer.replace("\r\n", "\n")
        events: list[dict[str, Any] | None] = []
        text_parts: list[str] = []
        while "\n\n" in buffer:
            raw_event, buffer = buffer.split("\n\n", 1)
            data_lines = [
                line[5:].lstrip()
                for line in raw_event.splitlines()
                if line.startswith("data:")
            ]
            if not data_lines:
                continue
            data = "\n".join(data_lines).strip()
            if data == "[DONE]":
                self.saw_done_token = True
                self.saw_terminal = True
                events.append(None)
                continue
            try:
                payload = json.loads(data)
            except json.JSONDecodeError:
                continue
            if not isinstance(payload, dict):
                continue
            events.append(payload)
            self._observe(payload, text_parts)
        return buffer, "".join(text_parts), events

    def _observe(self, payload: dict[str, Any], text_parts: list[str]) -> None:
        response = payload.get("response") if isinstance(payload.get("response"), dict) else {}
        resp_id = payload.get("id") or response.get("id")
        if isinstance(resp_id, str) and resp_id:
            self.response_id = resp_id

        error = payload.get("error") or response.get("error")
        event_type = payload.get("type")
        if error or event_type in ("response.failed", "error"):
            self.failed = True
            if self.error_message is None:
                fallback = str(payload.get("message") or "Upstream stream failed")
                self.error_message = _error_message(error) or fallback
        elif event_type == "response.incomplete":
            self.incomplete = True
        elif event_type == "response.completed":
            self.saw_terminal = True

        usage_source = response if response else payload
        self.usage = merge_token_usage(self.usage, usage_from_payload(usage_source))

        choices = payload.get("choices") or []
        for choice in choices:
            finish_reason = choice.get("finish_reason")
            if finish_reason:
                self.saw_terminal = True
            delta = (choice.get("delta") or {}).get("content")
            if isinstance(delta, str):
                text_parts.append(delta)
        if event_type == "response.output_text.delta" and isinstance(payload.get("delta"), str):
            text_parts.append(payload["delta"])

    def outgoing_chat_events(
        self, events: list[dict[str, Any] | None], model: str
    ) -> tuple[list[bytes], bool]:
        """把 Responses 事件转换成对外的 Chat chunk；返回 (chunks, 是否已发 [DONE])。"""
        chunks: list[bytes] = []
        done_sent = False
        for item in events:
            if item is None:
                continue
            if item.get("type") == "response.output_text.delta" and isinstance(item.get("delta"), str):
                if item["delta"]:
                    chunks.append(chat_stream_chunk(self.response_id, model, {"content": item["delta"]}))
            elif item.get("type") == "response.completed" and not self.failed:
                chunks.append(
                    chat_stream_chunk(
                        self.response_id,
                        model,
                        {},
                        finish_reason="stop",
                        usage=self.usage if self.usage.input_tokens is not None else None,
                    )
                )
                chunks.append(b"data: [DONE]\n\n")
                done_sent = True
        return chunks, done_sent


def _error_message(error: Any) -> str | None:
    if isinstance(error, dict) and isinstance(error.get("message"), str):
        return error["message"]
    if isinstance(error, str):
        return error
    return None
