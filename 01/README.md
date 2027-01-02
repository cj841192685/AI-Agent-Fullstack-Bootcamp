# 作业一：LLM 统一模型调用服务

面向 Agent Engineering Platform 的统一模型入口。统一入口接收标准 Chat Completions 请求结构，按 `model` 别名路由到对应上游协议（Chat Completions 或 Responses），由协议适配器转换请求体与响应格式；网关集中处理 Prompt 模板、结构化输出校验与有限修复、按模型限流、重试、熔断、用量与成本账本。

默认使用内存 Mock Transport 上游完成测试，不消耗真实模型额度。

## 已实现能力

- `POST /v1/chat/completions`：统一调用入口。相同请求字段（`messages`、`temperature`、`max_tokens`、`response_format`）与响应结构（`choices[].message.content`、Chat 风格 `usage`），仅更换 `model` 即可调用 Chat 或 Responses 协议上游
- `POST /v1/responses`：原生 Responses 兼容入口，路由到声明支持 Responses 的目标并透传 Responses 格式
- `GET /v1/models`：返回网关公开的模型别名
- 多供应商、模型别名、优先级路由与加权轮询；首选路由失败后重试与 fallback；轻量熔断器
- SSE 流式转发：同协议原样转发，Responses 上游在统一入口自动转换为 Chat chunk SSE；首字节发送后失败不换模型重发，客户端断开关闭上游
- `response_format`（`json_object` / `json_schema`）与 Responses `text.format`：非流式返回前统一去围栏解析 JSON 并校验，通过后返回无围栏 JSON 正文；失败有限修复，修复后仍失败返回 422
- Jinja2 Sandbox Prompt 模板、严格变量、显式版本、版本激活与历史版本回滚
- 进程内按「调用方指纹 + 模型」分桶令牌桶限流，超限返回 OpenAI 风格 429；全局并发上限
- SQLite 用量账本：记录输入/输出/缓存/推理 Token 分类、成本、总延迟、首业务文本 Token 延迟、重试与 fallback、Prompt 版本及失败错误；前置失败与参数校验失败同样入账
- Bearer / `X-API-Key` 鉴权、Docker / Compose、健康检查与 OpenAPI 文档

## 协议统一接入（`app/services/adapters.py`）

调用方请求 `POST /v1/chat/completions` 时，路由不按入口协议排除 `api: responses` 的路由目标；每条路由实际使用的协议由 `protocol_for_route` 决定：`api: both` 优先用入口原生协议，`api: chat` 用 Chat，`api: responses` 用 Responses。

- Chat → Chat：请求与 SSE 字节透传（仅替换 `model` 与 `stream`）。
- Chat → Responses（`build_upstream_body`）：
  - `system` / `developer` 消息合并为 `instructions`，其余消息映射为 `input` 列表；
  - `max_tokens`（或 `max_completion_tokens`）映射为 `max_output_tokens`；
  - `response_format.type=json_object` 映射为 `text.format={"type":"json_object"}`；`json_schema` 展平为 `text.format` 的 `type/name/schema/strict`；
  - 不传 Responses 不支持的 `stream_options`；Responses 流式 usage 从 `response.completed` 提取。
- 响应归一：非流式 Responses 响应转为 Chat Completion 结构（`chat_payload_from_responses`）；流式 Responses 的 `response.output_text.delta` 与 `response.completed` 转为 Chat `delta.content` chunk 与 `finish_reason` chunk，末尾发 `data: [DONE]`（`chat_stream_chunk`）。

证据：`tests/test_acceptance_fixes.py::test_unified_entry_switches_protocol_by_model_only_non_stream`（同一入口同一结构只换 `model`，验证两种上游路径/请求体与一致返回结构）、`test_unified_entry_streams_responses_upstream_as_chat_chunks`；原生 Responses 入口见 `tests/test_gateway.py::test_responses_api_and_auth_error`、`tests/test_reliability.py::test_responses_route_filters_incompatible_provider`。

## 结构化输出（`app/services/structured.py`）

- `json_object`：去 Markdown 代码围栏后做 `json.loads`，拒绝空正文、纯空白、`null`、非法 JSON 与截断 JSON。
- `json_schema`：在去围栏并解析 JSON 后执行本地 `jsonschema` 校验（如 `type` 非对象等由 Schema 本身拒绝）。
- 返回一致性：校验通过后以 `write_validated_content` 写回 `json.dumps(parsed, ensure_ascii=False)` 生成的无围栏正文，返回给调用方的正文与校验对象一致。
- 失败处理：模型正文非法时附带校验错误让模型修复，最多修复 `structured_output_retries` 次（默认 1），仍不合法返回 HTTP 422 `code="invalid_model_output"`（`structured_output_error`），不返回非法原文冒充成功。
- Schema 引用与定义错误：进入循环前用 `validator_for(schema).check_schema` 检查 Schema 定义（不合法直接 422 `code="invalid_json_schema"`、HTTP 层不调上游）；实例校验遇到 `$ref` 无法解析（`referencing.exceptions.Unresolvable`）或 SchemaError 时封装为 422 `invalid_json_schema`、`type="invalid_request_error"`，立即失败且不消耗模型修复重试。
- 流式输出透传或转换原生 Schema 约束，已发出的内容不做重发拼接；严格业务协议使用非流式接口。

证据：`test_json_object_rejects_invalid_empty_and_truncated_body`（空、空白、`null`、非法、截断、尾随内容 6 组用例）、`test_json_object_repair_and_schema_unfenced_response`（含围栏正文返回纯 JSON 断言）、`test_native_responses_entry_validates_and_normalizes_json`、`test_schema_ref_errors_and_invalid_schema_are_wrapped_as_422_without_repair`、`tests/test_gateway.py::test_structured_output_is_locally_validated_and_repaired`。

## 按模型限流（`app/core/rate_limit.py`、`app/api/routes.py`）

- 模型接口在鉴权与并发获取后调用 `rate_limiter.check(identity, payload.model)`，令牌桶以 `(identity, model)` 为键隔离；模型 A 超限返回 429 不影响同调用方的模型 B，非模型管理接口不占用模型桶。
- 令牌按 `requests_per_minute / 60` 速率补充，上限为 `burst`；桶为空时拒绝且不调用上游。

证据：`test_rate_limit_isolated_per_model_and_refills`（mock `time.monotonic` 验证 A 超限 B 可用，推进 61 秒后 A 恢复）与 `tests/test_gateway.py::test_gateway_rate_limit_uses_openai_error_shape`。

## 流式终态、错误与账本关联（`app/services/gateway.py`）

- `StreamTracker` 逐事件识别终态与错误：
  - 成功终态：Chat 收到 `[DONE]` 或非空 `finish_reason`；Responses 收到 `response.completed`。
  - 失败/非成功终态：事件含 `error` 对象、`type` 为 `response.failed`/`error`（流内错误），或 `response.incomplete`。
  - EOF 既无成功终态也无上述事件判定为无终态结束（`code="missing_terminal_event"`）。
- 流内错误或无终态结束时，`UsageEvent` 记 `status="error"`、`error_type="stream_error"` 并计入路由熔断失败，向前端发送错误 SSE 事件与 `[DONE]`；不作为 `success` 落账。
- 重试边界：网络/协议错误（含 `httpx.RemoteProtocolError` 等 `httpx.HTTPError`，在 `app/services/upstream.py` 统一封装为 `retryable=True` 的 `UpstreamError`）尚未向客户端 yield 任何字节时允许重试或切换路由；一旦已 yield 字节，断流直接报错结束，不换模型拼接。
- 前置失败入账：Prompt 查找/变量渲染、Schema 定义校验均在 `call_json` / `stream` 内部执行并记入 `UsageEvent`（含 `prompt_id`、指定的 `prompt_version`、`status="error"`、`status_code`）。流式前置失败在返回 `StreamingResponse` 前抛出，HTTP 状态码为真实的 404/422 JSON 而非 200 SSE。请求体 Pydantic 校验失败也在 `app/main.py` 的异常处理器写入账本。
- 退避上限：实际休眠为 `min(base_delay_seconds * 2^attempt * uniform(0.75, 1.25), max_delay_seconds)`，抖动后仍不超过配置上限 `max_delay_seconds`。

证据：`test_stream_inband_error_and_missing_terminal_are_not_recorded_as_success`、`test_responses_failed_event_is_not_success`、`test_prompt_preflight_failures_are_recorded_in_usage_ledger`、`test_request_validation_error_is_wrapped_and_recorded`、`test_upstream_protocol_error_falls_back_and_responses_usage_details`、`test_backoff_never_exceeds_configured_max_delay`、`tests/test_reliability.py::test_stream_never_falls_back_after_first_chunk`、`test_disconnect_closes_upstream_and_records_cancellation`。

## 用量与成本（`app/services/usage.py`）

`usage_from_payload` 返回 `TokenUsage(input_tokens, output_tokens, cached_tokens, reasoning_tokens)`：

- 输入/输出：`prompt_tokens`/`input_tokens`，`completion_tokens`/`output_tokens`。
- 缓存：识别 `prompt_tokens_details.cached_tokens`、`input_tokens_details.cached_tokens` 及 DeepSeek `prompt_cache_hit_tokens`。
- 推理：识别 `completion_tokens_details.reasoning_tokens` 与 Responses `output_tokens_details.reasoning_tokens`（推理 Token 已包含在输出 Token 内，成本只按输出 Token 计一次，不重复计费）。
- 未知语义：上游未提供某分类字段或未返回 `usage` 时记 `NULL`（接口返回 `null`），不冒充 `0`；输入或输出 Token 未知时成本记 `null`。
- 成本：有输入/输出 Token 且配置了 `pricing` 时计算，缓存部分按 `cached_input_per_million`（未配置则用输入单价）计费；`pricing` 未配置记 `null`。
- 账本记录请求 ID、调用方密钥短指纹（SHA-256 前 16 位，不记录原值）、入口路径、公开模型别名、供应商与真实模型、Prompt ID/版本；不记录 API Key 原值或 Prompt/用户正文。

证据：`test_usage_records_reasoning_and_cache_categories_and_preserves_unknown`、`test_upstream_protocol_error_falls_back_and_responses_usage_details`、`tests/test_reliability.py::test_missing_price_is_null_not_fake_zero`。

## 快速开始

要求 Python 3.10+，推荐 Python 3.12。

macOS / Linux：

```bash
cd 01
cp gateway.example.yaml gateway.yaml
cp .env.example .env
# 编辑 .env 和 gateway.yaml，至少设置一个已启用供应商的 API Key

python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
GATEWAY_CONFIG=gateway.yaml .venv/bin/python -m uvicorn app.main:app --reload --port 8000 --env-file .env
```

也可运行 `make run`（同样读取 `gateway.yaml` 与 `.env`）。Windows PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
$env:GATEWAY_CONFIG = "gateway.yaml"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000 --env-file .env
```

打开 OpenAPI <http://localhost:8000/docs>、健康检查 `/healthz`、就绪检查 `/readyz`。

## curl 示例

普通对话（`model` 只填别名，无需关心上游协议）：

```bash
curl http://localhost:8000/v1/chat/completions \
  -H 'Authorization: Bearer replace-with-a-long-random-secret' \
  -H 'Content-Type: application/json' \
  -d '{"model":"smart","messages":[{"role":"user","content":"解释什么是 Agent Loop"}],"max_tokens":800}'
```

结构化输出：

```bash
curl http://localhost:8000/v1/chat/completions \
  -H 'Authorization: Bearer replace-with-a-long-random-secret' \
  -H 'Content-Type: application/json' \
  -d '{
    "model":"smart",
    "messages":[{"role":"user","content":"提取：Ada，36岁"}],
    "response_format":{
      "type":"json_schema",
      "json_schema":{
        "name":"person",
        "schema":{"type":"object","properties":{"name":{"type":"string"},"age":{"type":"integer"}},"required":["name","age"],"additionalProperties":false}
      }
    }
  }'
```

流式：

```bash
curl -N http://localhost:8000/v1/chat/completions \
  -H 'Authorization: Bearer replace-with-a-long-random-secret' \
  -H 'Content-Type: application/json' \
  -d '{"model":"smart","stream":true,"messages":[{"role":"user","content":"写一个 SSE 示例"}]}'
```

Prompt 模板与版本：

```bash
# 发布并激活
curl http://localhost:8000/v1/prompts \
  -H 'Authorization: Bearer replace-with-a-long-random-secret' \
  -H 'Content-Type: application/json' \
  -d '{"id":"code-reviewer","name":"代码审查助手","role":"system","content":"你是 {{ language }} 代码审查助手。","activate":true}'

# 请求中引用
curl http://localhost:8000/v1/chat/completions \
  -H 'Authorization: Bearer replace-with-a-long-random-secret' \
  -H 'Content-Type: application/json' \
  -d '{"model":"smart","messages":[{"role":"user","content":"审查代码"}],"gateway_prompt":{"id":"code-reviewer","variables":{"language":"Python"}}}'
```

账本与流式检查点：

```bash
curl 'http://localhost:8000/admin/usage?limit=20' -H 'Authorization: Bearer replace-with-a-long-random-secret'
# 开启 stream_checkpoint.enabled 后：
curl http://localhost:8000/v1/streams/req_xxx/checkpoint -H 'Authorization: Bearer replace-with-a-long-random-secret'
```

流式检查点默认关闭（避免在未确定加密与保留策略前持久化正文），开启后状态为 `streaming`、`success`、`error` 或 `cancelled`。

## 模型路由配置

```yaml
models:
  coding:
    strategy: priority
    routes:
      - provider: vendor_a
        model: provider-chat-model
        api: chat
      - provider: vendor_b
        model: provider-resp-model
        api: responses
```

`POST /v1/chat/completions` 请求 `coding` 时，首选与 fallback 可混合 `chat` 与 `responses` 路由，适配器自动转换。`POST /v1/responses` 只路由到 `api: responses` 或 `both` 的目标。重试覆盖 `retry.retry_statuses` 内的状态码（默认 `[408, 409, 429, 500, 502, 503, 504]`）与 HTTP 层网络/超时错误；其它 4xx 不重试。`max_attempts_per_route` 与 `max_delay_seconds` 限制单路由尝试次数与退避上限。

## 错误语义

错误统一为 OpenAI 风格 `{"error": {"message", "type", "param", "code"}}`：

- `401`：网关 API Key 无效
- `404`：模型别名或 Prompt 不存在
- `422`：请求体校验失败（`validation_error`）、模板渲染失败（`prompt_render_error`）、Schema 定义/引用非法（`invalid_json_schema`）、模型结构化输出修复后仍失败（`invalid_model_output`）
- `429`：按「调用方 + 模型」限流触发或上游 429 且无法 fallback
- `502/503`：上游失败或没有健康路由
- 流开始后的错误或流内失败/无终态：SSE `data: {"error": ...}`，随后 `[DONE]`，账本记 `error`

## 验证

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check app tests
docker build -t unified-llm-gateway .
```

本地离线验证结果（Python 3.12.16，临时虚拟环境）：`pytest -q` 全量 **35 passed**（连跑两次均为 35 passed），`ruff check app tests` 输出 `All checks passed!`；示例 `gateway.example.yaml` 加载通过；在临时目录用真实 `uvicorn` 进程启动冒烟 `/healthz`、`/readyz`、`/v1/models` 鉴权通过。

当前执行环境未安装 Docker，镜像构建与容器启动未在本机执行。测试使用内存 Mock Transport 模拟上游，未调用付费模型接口。

## 已知边界

- 对外统一入口为 Chat Completions 消息结构；Responses 专属字段（如 `response.reasoning` 明细）只映射文本、Token 分类与结束状态。
- 限流、并发与熔断是单进程内存实现，多副本部署需迁移到共享存储（如 Redis），SQLite 也应按规模演进。
- Gateway 只负责模型调用与网关治理，不执行模型工具调用，也不决定 Agent 业务任务终态；工具权限和业务状态属于上层 Agent Harness。
