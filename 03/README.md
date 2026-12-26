# 作业三：基于 smolagents 的 Guarded Harness

模型负责决策，程序负责门禁、沙箱、审批、状态、审计、跨进程恢复与完成判定。公开入口 `GuardedHarness.run` 每次执行 smolagents `ToolCallingAgent` 主循环。

## 结构

```text
guarded_harness/
  models.py              枚举、ToolCall、Observation、RunState、WriteIntent 与序列化
  gate.py                参数 schema 校验、敏感路径与命令策略、连续重复检查、审批绑定与一次性消费
  workspace.py           统一敏感路径规则、路径边界、diff、源码摘要、命令白名单、进程组终止与截断
  state.py               Checkpoint 原子写（fsync + replace + 目录 fsync）、校验和与状态迁移
  audit.py               JSONL 追加审计、fsync 与哈希链
  completion.py          产物、源码改动、测试未篡改、当前源码摘要测试证据判定
  harness.py             公开主入口 run、审批 decide、Checkpoint load 恢复、写意图日志与预算控制
  smolagents_adapter.py  GuardedTool(Tool)、GuardedToolCallingAgent、模型记忆重建
  testing.py             继承 smolagents.models.Model 的离线 FakeModel
scripts/
  support.py             真实业务夹具（会话有效期）与有真实断言的业务测试
  recovery_worker.py     跨独立进程验证工作进程（暂停、决定、续跑、写后崩溃模拟）
  demo.py                生成跨进程恢复、写不重放与关键拒绝场景证据
  real_model_demo.py     DeepSeek deepseek-chat 真实修复任务
tests/                   test_gate.py、test_sandbox.py、test_state_checkpoint.py、test_audit.py、
                         test_harness_loop.py、test_completion.py
```

## 运行

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m pytest -q
.venv/bin/python scripts/demo.py
DEEPSEEK_API_KEY=... .venv/bin/python scripts/real_model_demo.py
```

`DEEPSEEK_API_KEY` 只通过环境变量传给运行进程，不写入任何项目文件或产物。

## 设计决策

- **统一接入 smolagents 循环**：公开入口 `GuardedHarness.run` 构造 `GuardedToolCallingAgent` 并调用 `agent.run(..., reset=False)`。通过 `GuardedTool(Tool)`、`step_callbacks` 与公开方法 `process_tool_calls` 装配门禁、沙箱、审批、审计、Checkpoint 与完成契约，无自建 propose 主循环。
- **原始调用编号与 `final_answer`**：smolagents 1.26 `agents.py:1375-1390` 在 `execute_tool_call` 中只传 `(name, arguments)` 并在工具前做参数校验，会绕过门禁审计并丢失 `ChatMessageToolCall.id`。`GuardedToolCallingAgent.process_tool_calls` 保留每个 `chat_tool_call.id`，串行把全部调用（含未知工具与 `final_answer`）交给 `GuardedHarness.call_tool`，将结果封装回 `ToolOutput`；被门禁拒绝或完成契约拒绝时返回 `is_final_answer=False` 的观察，循环继续，模型可修正后再次提交。
- **完成契约**：`final_answer` 先经 `Gate.evaluate`（schema 与非空校验）并写 `gate` 审计，再经 `CompletionContract` 判定产物非空、源码相对基线有改动、基线后测试文件未改、各必需范围最新测试通过且 `source_digest` 等于当前源码摘要。通过才迁移到 `completed` 并返回 `StopReason.COMPLETED`；拒绝写 `complete` 审计（`decision=deny`），耗尽剩余轮数仍未通过时以 `StopReason.COMPLETION_REJECTED` 失败停止。
- **参数、重复与写审批**：`TOOL_SCHEMAS` 统一校验类型（含布尔与整数区分）、必填、`additionalProperties=false`、`enum`、数值与长度范围，拒绝规则为 `schema_*`；同名同规范化参数连续重复达到 `repeat_threshold` 时拒绝 `repeated_action` 并以 `StopReason.REPEATED_ACTION` 停止。写审批绑定 `task_digest`、`tool`、`tool_call_id`、`args_digest` 与 `expires_at`，持久化在 `.harness/approvals.json`（原子写、每次操作重新读盘）；`decide` 只记录人的决定，下一次 `run` 重新校验绑定后先 `consume` 消费一次再执行，第二次消费抛 `ValueError`。
- **沙箱与命令**：`is_sensitive_path` 在 `Workspace.resolve`、读写、补丁、列表、检索、文件遍历与快照中统一生效（`.env`、`.env.*`、`*.pem`、`*.key`、`id_rsa`、`secrets/`、`.git/`、`.harness/`），Gate 捕获 `SandboxViolation.rule` 得到 `protected_path`。`run_command` 仅允许 `python -m pytest [-q] [tests/ 下已存在的安全相对目标]`，禁止 `sh -c`、`-c` 代码、其它参数与越界路径，且仍需审批；`run_tests` 只接受固定 `scope` 枚举。子进程以 `start_new_session=True` 启动，超时或 `cancel_event` 触发 `os.killpg(SIGKILL)`。`CommandResult` 与 `Observation` 都有 `truncated` 字段，截断文本带 `[TRUNCATED]` 标识。
- **写意图与恢复**：`write_file`、`apply_patch`、`run_tests`、`run_command` 执行前先将 `WriteIntent`（参数摘要与执行前工作区摘要）和 `intent` 审计落盘并原子保存 Checkpoint；完成后写 `execute` 审计并清除意图。`load` 与恢复 `run` 先检查 `pending_write`（存在则以 `StopReason.WRITE_INTENT_PENDING` 失败停止，绝不重放写操作），再核对 `workspace_digest`（外部改变则以 `StopReason.WORKSPACE_CHANGED` 失败停止）。每轮模型输出与工具观察持久化在 `model_history`，恢复时由 `restore_agent_memory` 重建 `TaskStep`/`ActionStep` 回 `agent.memory.steps`，预算上限与已消耗步数、调用次数、活跃时间、Token 一并从 Checkpoint 恢复，剩余额度连续。
- **审计与证据关联**：所有 `gate`、`approval`、`intent`、`execute`、`complete`、`model`、`stop` 审计写 `rule`、`decision`、`actor`、`tool_call_id`、`args_digest`，模型轮次写 `usage`（Token 数），测试执行写 `passed`、`exit_code`、`source_digest`，哈希链含 `prev_hash`/`hash` 并全部 fsync。

## 验收对照（要求、实现与证据一一对应）

| 中文要求 | 测试证据（函数名） | 运行产物证据（路径与位置） |
|---|---|---|
| 至少一次被拒绝调用，审计含 rule、decision、actor、toolCallId | `test_audit.py::test_toolcalling_agent_original_ids_flow_to_gate_and_audit`、`test_harness_loop.py::test_denied_and_rejected_final_then_model_recovers_to_complete` | `artifacts/demo_audit.jsonl` 中 `phase="gate"`、`tool_call_id="w_deny_env"`、`rule="protected_path"`、`decision="deny"`、`actor="system"`；`artifacts/demo_run.json` 的 `linkage_checks` |
| 一次完整任务关联门禁、沙箱、状态、审批与执行结果 | `test_harness_loop.py::test_full_business_repair_pauses_for_approval_and_completes_with_fresh_tests` | `artifacts/demo_run.json` 的 `steps`（每行含 `tool_call_id`、`gate_rule`、`approval`、`status`、`source_digest`、`exit_code`）、`diff`、`test_runs`；共用 `trace_id="demo-run"` |
| `final_answer` 经门禁与完成契约；无交付物被拒绝且不进完成态 | `test_completion.py::test_final_answer_without_deliverables_via_real_agent_cannot_enter_completed`、`test_harness_loop.py::test_denied_and_rejected_final_then_model_recovers_to_complete` | `artifacts/demo_scenarios.json` 第 1 项（`status="failed"`、`stop_reason="completion_rejected"`，两次原始 `tool_call_id` 的审计决定均为 `deny`） |
| 测试通过后又改源码，旧测试证据失效，须重跑当前版本 | `test_harness_loop.py::test_stale_evidence_rejected_then_rerun_current_source_allows_completion`、`test_completion.py::test_stale_test_evidence_blocks_until_rerun_on_current_digest` | `artifacts/demo_scenarios.json` 第 2 项（`stale_evidence` 非空、`stop_reason="completion_rejected"`）；重跑后完成见测试断言 |
| 达到最大轮数或预算以明确 StopReason 停止，不伪装成功 | `test_harness_loop.py::test_budget_limits_stop_with_explicit_reasons` | `artifacts/demo_scenarios.json` 第 3、4 项（`max_steps`、`max_tool_calls`），测试另覆盖 `max_time_budget`、`max_token_budget` |
| 真实 `ToolCallingAgent` 的离线 FakeModel 集成与原始 id 一致 | `test_harness_loop.py::test_public_run_calls_real_toolcalling_agent_loop`（间谍包装 `MultiStepAgent.run` 验证真实调用 smolagents）、`test_audit.py::test_toolcalling_agent_original_ids_flow_to_gate_and_audit` | `artifacts/pytest.txt` 全量通过记录；`artifacts/demo_run.json` 步骤与审计使用同一批固定 `tool_call_id`（如 `w_patch`、`w_final`） |
| 执行前参数 schema 校验、连续重复检查与完整审批绑定 | `test_gate.py::test_gate_schema_rejects_missing_required_and_additional_properties`、`test_gate_schema_rejects_wrong_types_and_bool_integer_confusion`、`test_gate_schema_rejects_enum_and_range_violations`、`test_consecutive_repeat_detection_ignores_non_consecutive_history`、`test_approval_bound_to_task_tool_call_args_expiry_and_decided_once`、`test_approval_cross_process_binding_decision_and_single_consume` | `artifacts/demo_audit.jsonl` 中 `gate` 与 `approval` 阶段记录；`artifacts/demo_resume.json` 的 `write_executed_exactly_once`（含跨进程二次消费被拒绝） |
| 敏感路径统一拦截、完整命令约束、进程组终止与取消、截断标识 | `test_gate.py::test_gate_and_workspace_share_sensitive_read_write_rules`、`test_gate.py::test_command_policy_checks_full_command_and_targets_not_only_program_name`、`test_sandbox.py::test_sensitive_files_blocked_in_read_write_list_search_and_snapshot`、`test_sandbox.py::test_timeout_kills_entire_process_group_non_attack`、`test_sandbox.py::test_cancel_event_propagates_to_subprocess_and_marks_cancelled`、`test_sandbox.py::test_output_truncation_flag_marker_and_observation` | 上述非攻击性测试仅在测试临时目录生成睡眠与定时写标记的子进程，断言超时后标记文件不出现、取消标记与截断标记明确 |
| 计划与预算持久化、写意图落盘、恢复不重放与工作区核对、模型进度恢复 | `test_state_checkpoint.py::test_checkpoint_roundtrip_preserves_plan_budget_history_and_pending`、`test_independent_process_readonly_resume_budget_and_history_continuity`、`test_independent_process_write_intent_crash_is_never_replayed`、`test_independent_process_external_workspace_change_stops`、`test_independent_process_approved_write_runs_once_and_completes` | `artifacts/demo_resume.json`（3 个不同 `worker_pid` 完成审批与恢复、预算连续、模型历史命中、审批补丁只执行 1 次；`returncode=23` 的真实崩溃子进程后新进程 `write_intent_pending` 停止且 `model_calls_made=0`；外部改文件触发 `workspace_changed`）；子进程完整日志见 `artifacts/worker_*.txt` |
| 真实业务断言：修复前失败、补丁、修复后通过才完成 | 所有演示工作区由 `scripts/support.py` 写入 `is_session_valid`（`issued_at <= now < expires_at`）与 `test_target_active_session_is_valid`、`test_boundary_expires_at_expiry_timestamp`、`test_regression_before_issuance_is_invalid`，无恒真断言 | `artifacts/demo_run.json` 与 `artifacts/real_model_run.json` 的 `test_runs` 先出现 `target`、`boundary` `exit_code=1` 失败，再 `apply_patch`，再三组 `passed=true`；`diff` 对应同一源码变更；`artifacts/real_model_audit.jsonl` 含 `usage`、失败与通过的 `execute` 记录及哈希链 |

## 产物索引

- `artifacts/pytest.txt`：全量 `pytest -q` 实际输出。
- `artifacts/demo_run.json`、`artifacts/demo_audit.jsonl`：离线确定性 FakeModel 完整任务，跨三个独立子进程执行并共享 `trace_id` 与原始 `tool_call_id`。
- `artifacts/demo_resume.json` 与 `artifacts/worker_*.txt`：跨进程恢复、审批一次性消费、崩溃后写不重放、外部改工作区停止的汇总与每个子进程的命令、pid、返回码、stdout/stderr。
- `artifacts/demo_scenarios.json`：无交付物声称完成、旧测试证据失效、最大轮数、最大工具调用数、连续重复动作五类停止结果。
- `artifacts/real_model_run.json`、`artifacts/real_model_audit.jsonl`：DeepSeek `deepseek-chat`（`https://api.deepseek.com/v1`）经 `GuardedHarness.run` 完成的修复记录，含 `usage`、修复前失败、补丁审批、修复后通过、`diff` 与审计哈希链。

## 边界

- 沙箱是路径、命令策略与独立进程组约束，不是容器或虚拟机隔离；`run_tests` 会执行工作区测试代码，完成契约通过拒绝基线后测试文件变更降低篡改测试的风险。
- 演示与测试中的「人工决定」由宿主脚本调用 `decide` 写入，未接入外部人工审批 UI 或消息队列；跨进程恢复依赖共享文件系统上的 `.harness` 目录与审计文件，未验证多机并发写同一 Checkpoint。
- 真实模型结果依赖 DeepSeek 外部接口与网络，非离线可重复断言；离线可重复验收以 FakeModel 测试与 `scripts/demo.py` 为准。
- 未使用外部 Elasticsearch 或容器执行环境；未在作业平台提交表单或修改平台评论。
