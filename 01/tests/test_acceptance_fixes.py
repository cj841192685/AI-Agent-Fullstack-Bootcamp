"""助教批改与飞书核心要求的确定性回归测试（不访问外部模型）。"""

from __future__ import annotations

import json

import httpx
import pytest

from app.services.gateway import GatewayService
from tests.conftest import gateway_client, make_config

PERSON_SCHEMA = {
    "type": "object",
    "properties": {"name": {"type": "string"}},
    "required": ["name"],
    "additionalProperties": False,
}


def chat_payload(content: str, **extra) -> dict:
    return {
        "id": "chatcmpl_u",
        "object": "chat.completion",
        "model": "upstream-model",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
        **extra,
    }


def responses_payload(text: str, **extra) -> dict:
    return {
        "id": "resp_u",
        "object": "response",
        "model": "upstream-resp",
        "status": "completed",
        "output_text": text,
        "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}],
        "usage": {"input_tokens": 4, "output_tokens": 2, "total_tokens": 6},
        **extra,
    }


def dual_protocol_config(tmp_path, **overrides):
    overrides.setdefault(
        "models",
        {
            "chat-only": {
                "strategy": "priority",
                "routes": [{"provider": "primary", "model": "upstream-chat", "api": "chat"}],
            },
            "resp-only": {
                "strategy": "priority",
                "routes": [{"provider": "fallback", "model": "upstream-resp", "api": "responses"}],
            },
        },
    )
    return make_config(tmp_path / "gateway.db", **overrides)


@pytest.mark.asyncio
async def test_unified_entry_switches_protocol_by_model_only_non_stream(tmp_path, auth_headers):
    seen: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append((request.url.path, body))
        if request.url.path == "/v1/chat/completions":
            return httpx.Response(200, json=chat_payload('{"answer": 30}'))
        assert request.url.path == "/v1/responses"
        return httpx.Response(200, json=responses_payload('```json\n{"answer": 30}\n```'))

    config = dual_protocol_config(tmp_path)
    async with gateway_client(config, handler) as client:
        results = []
        for model in ("chat-only", "resp-only"):
            response = await client.post(
                "/v1/chat/completions",
                headers=auth_headers,
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": "只输出 JSON"},
                        {"role": "user", "content": "1+1=?"},
                    ],
                    "temperature": 0.1,
                    "max_tokens": 256,
                    "response_format": {"type": "json_object"},
                },
            )
            assert response.status_code == 200
            results.append(response.json())

        for item in results:
            assert json.loads(item["choices"][0]["message"]["content"]) == {"answer": 30}
            assert not item["choices"][0]["message"]["content"].strip().startswith("```")
        assert results[0]["choices"] == results[1]["choices"]

        chat_req = seen[0][1]
        assert seen[0][0] == "/v1/chat/completions"
        assert "messages" in chat_req and chat_req["max_tokens"] == 256

        resp_req = seen[1][1]
        assert seen[1][0] == "/v1/responses"
        assert "messages" not in resp_req and "max_tokens" not in resp_req
        assert resp_req["max_output_tokens"] == 256
        assert resp_req["text"]["format"]["type"] == "json_object"
        assert resp_req["instructions"] == "只输出 JSON"


@pytest.mark.asyncio
async def test_unified_entry_streams_responses_upstream_as_chat_chunks(tmp_path, auth_headers):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/responses"
        sse = (
            'event: response.created\ndata: {"type":"response.created","response":{"id":"resp_s"}}\n\n'
            'event: response.output_text.delta\ndata: {"type":"response.output_text.delta","delta":"你"}\n\n'
            'event: response.output_text.delta\ndata: {"type":"response.output_text.delta","delta":"好"}\n\n'
            'event: response.completed\ndata: {"type":"response.completed","response":{"id":"resp_s",'
            '"status":"completed","usage":{"input_tokens":5,"output_tokens":2,'
            '"output_tokens_details":{"reasoning_tokens":1}}}}\n\n'
        )
        return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})

    config = dual_protocol_config(tmp_path)
    async with gateway_client(config, handler) as client:
        async with client.stream(
            "POST",
            "/v1/chat/completions",
            headers=auth_headers,
            json={"model": "resp-only", "messages": [{"role": "user", "content": "hi"}], "stream": True},
        ) as response:
            raw = (await response.aread()).decode("utf-8")
        assert response.status_code == 200
        assert "data: [DONE]" in raw
        chunks = [
            json.loads(line[5:].strip())
            for line in raw.splitlines()
            if line.startswith("data:") and line[5:].strip() != "[DONE]"
        ]
        text = "".join(c["choices"][0]["delta"].get("content") or "" for c in chunks if c.get("choices"))
        assert text == "你好"
        usage = (await client.get("/admin/usage", headers=auth_headers)).json()["data"][0]
        assert usage["status"] == "success"
        assert usage["input_tokens"] == 5
        assert usage["output_tokens"] == 2
        assert usage["reasoning_tokens"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_text", ["", "   ", "null", "not json at all", '{"a": ', '{"a": 1} trailing'])
async def test_json_object_rejects_invalid_empty_and_truncated_body(tmp_path, auth_headers, bad_text):
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=chat_payload(bad_text))

    config = dual_protocol_config(tmp_path, structured_output_retries=1)
    async with gateway_client(config, handler) as client:
        response = await client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={
                "model": "chat-only",
                "messages": [{"role": "user", "content": "hi"}],
                "response_format": {"type": "json_object"},
            },
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_model_output"
        assert calls == 2  # 1 次原始 + 1 次有限修复，未修复成功后不冒充成功
        usage = (await client.get("/admin/usage", headers=auth_headers)).json()["data"][0]
        assert usage["status"] == "error"


@pytest.mark.asyncio
async def test_json_object_repair_and_schema_unfenced_response(tmp_path, auth_headers):
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=chat_payload('{"name": "Ada"}' if calls > 1 else 'not-json'))

    config = dual_protocol_config(tmp_path)
    async with gateway_client(config, handler) as client:
        r1 = await client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={
                "model": "chat-only",
                "messages": [{"role": "user", "content": "hi"}],
                "response_format": {"type": "json_object"},
            },
        )
        assert r1.status_code == 200
        assert r1.json()["choices"][0]["message"]["content"] == '{"name": "Ada"}'

    schema_calls = 0

    def fenced_handler(_: httpx.Request) -> httpx.Response:
        nonlocal schema_calls
        schema_calls += 1
        return httpx.Response(200, json=chat_payload('```json\n{"name": "Lin"}\n```'))

    async with gateway_client(config, fenced_handler) as client:
        r2 = await client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={
                "model": "chat-only",
                "messages": [{"role": "user", "content": "hi"}],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "person", "schema": PERSON_SCHEMA},
                },
            },
        )
        assert r2.status_code == 200
        content = r2.json()["choices"][0]["message"]["content"]
        assert content == '{"name": "Lin"}'
        assert schema_calls == 1


@pytest.mark.asyncio
async def test_schema_ref_errors_and_invalid_schema_are_wrapped_as_422_without_repair(tmp_path, auth_headers):
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=chat_payload('{"x": 1}'))

    config = dual_protocol_config(tmp_path)
    async with gateway_client(config, handler) as client:
        bad_ref = await client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={
                "model": "chat-only",
                "messages": [{"role": "user", "content": "hi"}],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "broken",
                        "schema": {"type": "object", "properties": {"x": {"$ref": "#/$defs/missing"}}},
                    },
                },
            },
        )
        bad_type = await client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={
                "model": "chat-only",
                "messages": [{"role": "user", "content": "hi"}],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "broken", "schema": {"type": 123}},
                },
            },
        )
        assert bad_ref.status_code == 422
        assert bad_ref.json()["error"]["code"] == "invalid_json_schema"
        assert bad_ref.json()["error"]["type"] == "invalid_request_error"
        assert bad_type.status_code == 422
        assert bad_type.json()["error"]["code"] == "invalid_json_schema"
        assert calls == 1  # 只有缺本地 $ref 到达过一次上游校验；schema 结构非法在上游前拒绝

        valid_ref = await client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={
                "model": "chat-only",
                "messages": [{"role": "user", "content": "hi"}],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "ok",
                        "schema": {
                            "type": "object",
                            "$defs": {"num": {"type": "integer"}},
                            "properties": {"x": {"$ref": "#/$defs/num"}},
                            "required": ["x"],
                        },
                    },
                },
            },
        )
        assert valid_ref.status_code == 200
        assert json.loads(valid_ref.json()["choices"][0]["message"]["content"]) == {"x": 1}
        assert calls == 2


@pytest.mark.asyncio
async def test_rate_limit_isolated_per_model_and_refills(tmp_path, auth_headers, monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr("app.core.rate_limit.time.monotonic", lambda: clock["now"])

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(200, json=chat_payload("ok", model=body["model"]))

    config = make_config(
        tmp_path / "gateway.db",
        rate_limit={"enabled": True, "requests_per_minute": 60, "burst": 1},
        models={
            "model-a": {"routes": [{"provider": "primary", "model": "up-a", "api": "chat"}]},
            "model-b": {"routes": [{"provider": "primary", "model": "up-b", "api": "chat"}]},
        },
    )
    async with gateway_client(config, handler) as client:
        first_a = await client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={"model": "model-a", "messages": [{"role": "user", "content": "hi"}]},
        )
        again_a = await client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={"model": "model-a", "messages": [{"role": "user", "content": "hi"}]},
        )
        first_b = await client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={"model": "model-b", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert first_a.status_code == 200
        assert again_a.status_code == 429
        assert first_b.status_code == 200

        clock["now"] += 61.0
        refill_a = await client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={"model": "model-a", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert refill_a.status_code == 200


@pytest.mark.asyncio
async def test_stream_inband_error_and_missing_terminal_are_not_recorded_as_success(tmp_path, auth_headers):
    sse_error = 'data: {"error":{"message":"upstream boom","type":"server_error"}}\n\n'
    sse_open = 'data: {"id":"c1","choices":[{"index":0,"delta":{"content":"partial"}}]}\n\n'

    responses = [
        sse_open + sse_error,
        sse_open,  # 无 [DONE] 也无 finish_reason 的静默 EOF
    ]

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=responses.pop(0).encode(), headers={"content-type": "text/event-stream"}
        )

    config = dual_protocol_config(tmp_path)
    async with gateway_client(config, handler) as client:
        for _ in range(2):
            async with client.stream(
                "POST",
                "/v1/chat/completions",
                headers=auth_headers,
                json={"model": "chat-only", "messages": [{"role": "user", "content": "hi"}], "stream": True},
            ) as response:
                await response.aread()
        rows = (await client.get("/admin/usage", headers=auth_headers)).json()["data"]
        assert len(rows) == 2
        assert all(row["status"] == "error" for row in rows)
        assert all(row["error_type"] for row in rows)


@pytest.mark.asyncio
async def test_responses_failed_event_is_not_success(tmp_path, auth_headers):
    sse = (
        'data: {"type":"response.output_text.delta","delta":"部分"}\n\n'
        'data: {"type":"response.failed","response":{"id":"r1","status":"failed",'
        '"error":{"message":"safety block"}}}\n\n'
    )

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})

    config = make_config(tmp_path / "gateway.db")
    async with gateway_client(config, handler) as client:
        async with client.stream(
            "POST",
            "/v1/responses",
            headers=auth_headers,
            json={"model": "smart", "input": "hi", "stream": True},
        ) as response:
            await response.aread()
        row = (await client.get("/admin/usage", headers=auth_headers)).json()["data"][0]
        assert row["status"] == "error"
        assert "safety block" in (row["error_message"] or "")


@pytest.mark.asyncio
async def test_prompt_preflight_failures_are_recorded_in_usage_ledger(tmp_path, auth_headers):
    def handler(_: httpx.Request) -> httpx.Response:
        raise AssertionError("模板渲染失败不得调用上游")

    config = make_config(tmp_path / "gateway.db")
    async with gateway_client(config, handler) as client:
        await client.post(
            "/v1/prompts",
            headers=auth_headers,
            json={"id": "strict", "name": "Strict", "content": "Hello {{ name }}"},
        )
        r1 = await client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={
                "model": "smart",
                "messages": [{"role": "user", "content": "hi"}],
                "gateway_prompt": {"id": "strict", "variables": {}},
            },
        )
        r2 = await client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={
                "model": "smart",
                "stream": True,
                "messages": [{"role": "user", "content": "hi"}],
                "gateway_prompt": {"id": "missing", "version": 3, "variables": {}},
            },
        )
        assert r1.status_code == 422
        assert r2.status_code == 404
        rows = (await client.get("/admin/usage", headers=auth_headers)).json()["data"]
        assert len(rows) == 2
        assert all(row["status"] == "error" for row in rows)
        by_prompt = {row["prompt_id"]: row for row in rows}
        assert by_prompt["strict"]["status_code"] == 422
        assert by_prompt["strict"]["prompt_version"] is None
        assert by_prompt["missing"]["prompt_version"] == 3


@pytest.mark.asyncio
async def test_usage_records_reasoning_and_cache_categories_and_preserves_unknown(tmp_path, auth_headers):
    payloads = [
        {
            "prompt_tokens": 100,
            "completion_tokens": 40,
            "total_tokens": 140,
            "prompt_tokens_details": {"cached_tokens": 60},
            "completion_tokens_details": {"reasoning_tokens": 25},
            "prompt_cache_hit_tokens": 60,
            "prompt_cache_miss_tokens": 40,
        },
        {
            "prompt_tokens": 50,
            "completion_tokens": 10,
            "prompt_cache_hit_tokens": 20,
        },
        {},
    ]

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_payload("ok", usage=payloads.pop(0)))

    config = make_config(
        tmp_path / "gateway.db",
        models={"smart": {"routes": [{"provider": "primary", "model": "primary-model", "api": "chat"}]}},
        pricing={
            "primary-model": {
                "input_per_million": 2,
                "output_per_million": 10,
                "cached_input_per_million": 0.5,
            }
        },
    )
    async with gateway_client(config, handler) as client:
        for _ in range(3):
            r = await client.post(
                "/v1/chat/completions",
                headers=auth_headers,
                json={"model": "smart", "messages": [{"role": "user", "content": "hi"}]},
            )
            assert r.status_code == 200
        rows = (await client.get("/admin/usage", headers=auth_headers)).json()["data"]
        # recent 按时间倒序，从后往前对应请求顺序
        oldest = list(reversed(rows))
        u0, u1, u2 = oldest
        assert (
            u0["input_tokens"],
            u0["output_tokens"],
            u0["cached_tokens"],
            u0["reasoning_tokens"],
        ) == (100, 40, 60, 25)
        assert u0["cost_usd"] == pytest.approx((40 * 2 + 60 * 0.5 + 40 * 10) / 1_000_000)
        assert (u1["cached_tokens"], u1["reasoning_tokens"]) == (20, None)
        assert (
            u2["input_tokens"],
            u2["output_tokens"],
            u2["cached_tokens"],
            u2["reasoning_tokens"],
        ) == (None, None, None, None)
        assert u2["cost_usd"] is None


@pytest.mark.asyncio
async def test_backoff_never_exceeds_configured_max_delay(tmp_path, monkeypatch):
    config = make_config(
        tmp_path / "gateway.db",
        retry={"max_attempts_per_route": 5, "base_delay_seconds": 2.0, "max_delay_seconds": 4.0},
    )
    service = GatewayService(config, None, None, None, None)  # type: ignore[arg-type]
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr("app.services.gateway.asyncio.sleep", fake_sleep)
    monkeypatch.setattr("app.services.gateway.random.uniform", lambda a, b: b)
    for attempt in range(6):
        await service._backoff(attempt)
    assert all(0 < value <= 4.0 for value in slept)


@pytest.mark.asyncio
async def test_native_responses_entry_validates_and_normalizes_json(tmp_path, auth_headers):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["text"]["format"]["type"] == "json_object"
        return httpx.Response(200, json=responses_payload('```json\n{"ok": true}\n```'))

    config = make_config(tmp_path / "gateway.db")
    async with gateway_client(config, handler) as client:
        response = await client.post(
            "/v1/responses",
            headers=auth_headers,
            json={
                "model": "smart",
                "input": "hi",
                "text": {"format": {"type": "json_object"}},
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["output_text"] == '{"ok": true}'
        assert body["output"][0]["content"][0]["text"] == '{"ok": true}'


@pytest.mark.asyncio
async def test_request_validation_error_is_wrapped_and_recorded(tmp_path, auth_headers):
    def handler(_: httpx.Request) -> httpx.Response:
        raise AssertionError("非法请求体不得调用上游")

    config = make_config(tmp_path / "gateway.db")
    async with gateway_client(config, handler) as client:
        response = await client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={"model": "smart"},
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "validation_error"
        rows = (await client.get("/admin/usage", headers=auth_headers)).json()["data"]
        assert len(rows) == 1
        assert rows[0]["status"] == "error"
        assert rows[0]["status_code"] == 422
        assert rows[0]["requested_model"] == "smart"


@pytest.mark.asyncio
async def test_upstream_protocol_error_falls_back_and_responses_usage_details(tmp_path, auth_headers):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "primary.test":
            raise httpx.RemoteProtocolError("peer closed without response", request=request)
        return httpx.Response(
            200,
            json=responses_payload(
                "done",
                usage={
                    "input_tokens": 20,
                    "output_tokens": 9,
                    "input_tokens_details": {"cached_tokens": 7},
                    "output_tokens_details": {"reasoning_tokens": 4},
                },
            ),
        )

    config = make_config(tmp_path / "gateway.db")
    async with gateway_client(config, handler) as client:
        response = await client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={"model": "smart", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert response.status_code == 200
        assert calls[0] == "primary.test" and "fallback.test" in calls
        row = (await client.get("/admin/usage", headers=auth_headers)).json()["data"][0]
        assert row["status"] == "success"
        assert row["upstream_model"] == "fallback-model"
        assert row["cached_tokens"] == 7 and row["reasoning_tokens"] == 4
