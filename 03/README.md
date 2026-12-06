# 作业三：基于 smolagents 实现 Guarded Harness

模型负责决策，程序负责门禁、Sandbox、状态、审计、恢复与完成判定。smolagents 的 `ToolCallingAgent` 不重写，工具调用接到 harness。

## 结构

```text
guarded_harness/
  models.py              状态、动作、审计阶段等枚举与数据结构
  gate.py                放行 / 拒绝 / 人工审批，审批落盘且一次性消费
  workspace.py           路径边界、读写、diff、源码摘要、命令执行
  state.py               Checkpoint 原子写、校验和、状态迁移
  audit.py               JSONL 审计 + 哈希链
  completion.py          产物、源码改动、当前版本测试证据
  harness.py             propose → gate → execute → observe → checkpoint
  smolagents_adapter.py  smolagents 工具封装与审批暂停
tests/                   六个测试文件，覆盖拒绝、沙箱、恢复、审计、循环、完成判定
scripts/
  demo.py                确定性端到端演示与关键场景
  real_model_demo.py     真实 DeepSeek 模型任务
  support.py             两个入口共用的工作区与步骤报告
```

## 运行

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m pytest -q
PYTHONPATH=. .venv/bin/python scripts/demo.py
DEEPSEEK_API_KEY=... PYTHONPATH=. .venv/bin/python scripts/real_model_demo.py
```

## 运行证据

| 文件 | 内容 |
|---|---|
| `artifacts/pytest.txt` | 全量测试的实际输出 |
| `artifacts/demo_run.json` | 一次完整任务：步骤表按 `tool_call_id` 对齐 Gate 决策、审批、执行结果与测试证据 |
| `artifacts/demo_audit.jsonl` | 同一 trace 的审计链，含 phase、rule、decision、actor、tool_call_id |
| `artifacts/demo_resume.json` | 审批暂停时的 Checkpoint，以及恢复后的状态、Diff 与完成判定 |
| `artifacts/demo_scenarios.json` | 无交付物、旧测试证据、轮数耗尽三类拒绝结果 |
| `artifacts/real_model_run.json` | 真实 DeepSeek 模型的仓库分析任务：步骤表、Diff、测试证据、完成判定 |
| `artifacts/real_model_audit.jsonl` | 真实模型任务的审计链 |

## 验收对照

| 要求 | 实现 | 证据 |
|---|---|---|
| 被拒绝的调用可审计 | Gate 拒绝越界路径，AuditLog 记录规则、决定、执行者与调用编号 | `artifacts/demo_audit.jsonl` 中 `phase=gate`、`rule=path_escape`、`decision=deny`、`tool_call_id=deny-1` |
| 完整任务可关联 | 步骤表、审计、Checkpoint 共用 `trace_id` 与 `tool_call_id` | `artifacts/demo_run.json` 的 `steps` |
| 无交付物不能完成 | 完成契约校验产物、源码改动和测试证据；失败即终止为 `failed` | `artifacts/demo_scenarios.json` 第一项 |
| 旧测试证据失效 | 测试运行前取源码摘要，源码变化后判为过期 | `artifacts/demo_scenarios.json` 第二项 |
| 轮数或预算耗尽 | `max_steps`、`max_tool_calls` 触发明确 `StopReason` | `artifacts/demo_scenarios.json` 第三项 |
| 全量测试可重复 | 六个测试文件，不依赖网络与模型 | `artifacts/pytest.txt` |
| 真实模型任务 | DeepSeek `deepseek-chat` 修复 `src/app.py`，审批后继续写报告并分别运行三组测试 | `artifacts/real_model_run.json`、`artifacts/real_model_audit.jsonl` |

## 设计决策

- 审批绑定 `tool_call_id` 与参数摘要，默认 300 秒过期、单次消费，写入 `.harness/approvals.json`，进程重启后仍可恢复。
- Checkpoint 保存完整 `RunState` 与基线文本；恢复时还原基线，Diff 与完成判定不受重启影响。
- 工具调用统一走 `_handle_tool`；主循环与 smolagents 适配层共用 Gate、审批、审计与预算，拒绝调用在两条入口都会留下审计。
- smolagents 工具顺序执行，审计追加加锁；并行工具调用不能分叉哈希链或竞争运行状态。
- 真实模型首次源码修改停在审批；`decide` 执行人工决定后，用新 agent 继续剩余任务。smolagents 对话内存不跨暂停保留。
- 完成判定失败即结束任务，不把模型口头完成当作成功。

## 边界

- Sandbox 是路径与命令白名单，不是容器隔离；`run_tests` 会执行仓库内的测试代码。
- 真实模型暂停审批后需要重建 agent；smolagents 的对话内存不跨进程或暂停保留。
