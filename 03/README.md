# 作业三：基于 smolagents 的 Guarded Harness

模型负责决策，程序负责门禁、沙箱、审批、状态、审计、跨进程恢复与完成判定。公开入口 `GuardedHarness.run` 每次执行 smolagents `ToolCallingAgent` 主循环，使其能够完成「测试修复」与「代码理解」两类仓库任务。

## 结构

```text
guarded_harness/
  models.py              枚举、ToolCall、Observation、RunState（run_id）、Decision（沙箱结论）、WriteIntent
  gate.py                参数 schema 校验、敏感路径与命令策略、连续重复检查、审批绑定 run_id 与一次性消费
  workspace.py           敏感路径规则、路径边界、diff、源码摘要、命令白名单、子进程环境白名单、进程组终止与截断
  state.py               Checkpoint 原子写、校验和与带审计的状态迁移 transition
  audit.py               JSONL 追加审计、连续 seq、run_id、fsync 与哈希链
  completion.py          产物非空、源码依据关键词（可选）、源码改动策略、测试未篡改与当前摘要测试证据判定
  harness.py             公开主入口 run、审批 decide、Checkpoint load 恢复、写意图日志与预算控制
  smolagents_adapter.py  GuardedTool(Tool)、GuardedToolCallingAgent、模型记忆重建
  testing.py             继承 smolagents.models.Model 的离线 FakeModel
scripts/
  support.py             真实业务夹具（会话有效期）与有真实断言的业务测试、审批代行循环 run_with_approvals
  recovery_worker.py     跨独立进程验证工作进程（暂停、决定、续跑、写后崩溃模拟）
  demo.py                生成跨进程恢复、产物审批、写不重放与关键拒绝场景证据
  real_model_demo.py     DeepSeek deepseek-chat 真实修复任务脚本（本次离线验收未执行）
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

`DEEPSEEK_API_KEY` 只通过环境变量传给运行进程，不写入项目文件、测试日志或产物；沙箱子进程不继承该变量。

## 设计决策

- **统一接入 smolagents 循环**：`GuardedHarness.run` 构造 `GuardedToolCallingAgent` 并调用 `agent.run(..., reset=False)`，通过 `GuardedTool(Tool)`、`step_callbacks` 与公开方法 `process_tool_calls` 装配门禁、沙箱、审批、审计、Checkpoint 与完成契约。保留每个 `ChatMessageToolCall.id` 传入 `call_tool` 并写审计；被门禁或完成契约拒绝时返回 `is_final_answer=False` 观察让模型继续修正。混合批次中的 `final_answer` 由 `reject_mixed_final` 拒绝。
- **源码与产物统一写审批**：`Gate.evaluate` 对 `WRITE_TOOLS`（`write_file`、`apply_patch`）不再按 `workspace.is_output` 放行，统一要求人工审批（`rule="write_approval"`），`run_command` 同样需审批（`command_approval`）。`decide` 只记录人的决定并把状态迁移到 `running`，下一次 `run` 在 `_settle_pending_approval` 中重新复核并先 `consume` 消费再执行落盘。产物在批准执行前不出现在磁盘或被覆盖前保持旧内容。`smolagents_adapter.py` 的 `TOOL_DESCRIPTIONS` 同步告知模型该策略。
- **审批绑定独立运行编号与全要素**：`ApprovalRecord` 含 `run_id`（独立运行编号，等于本次运行 `RunState.trace_id`，`RunState.run_id` 属性同值）、`task_digest`、`tool`、`tool_call_id`、`args_digest`、`expires_at`，原子持久化在 `.harness/approvals.json` 并在每次操作重新读盘。`ApprovalStore.issue` 与 `consume` 强制传入 `run_id` 并核对匹配；`Gate.evaluate(..., run_id=...)` 校验 token 的 `run_id`；`run_id` 不匹配抛出 `ValueError` 或返回 `approval_invalid` 拒绝。跨进程恢复后 `run_id` 不变；任务文本相同但 `run_id` 不同的审批不能串用。
- **参数、敏感规则与重复动作**：`TOOL_SCHEMAS` 校验类型（布尔与整数区分）、必填、`additionalProperties=false`、`enum`、数值与长度范围。同名同规范化参数连续重复达到 `repeat_threshold` 拒绝 `repeated_action` 并以 `StopReason.REPEATED_ACTION` 停止。`is_sensitive_path` 在 `Workspace.resolve`、读写、补丁、列表、检索、遍历与快照中统一生效。`run_command` 仅允许 `python -m pytest [-q] [tests/ 下已存在的安全相对目标]` 且需审批。
- **子进程执行边界**：`sandbox_environment` 只构造 `PATH`、`PYTHONPATH`、`HOME`、`LANG` 四个环境变量传给子进程，父进程凭据不进入子进程环境。子进程以 `start_new_session=True` 启动，超时或 `cancel_event` 触发 `os.killpg(SIGKILL)`；`CommandResult` 与 `Observation` 均有 `truncated` 字段与 `[TRUNCATED]` 标识。
- **完成契约与代码理解**：`CompletionContract` 检查必需产物存在非空、测试文件相对基线未改；测试修复契约（默认 `require_source_change=True`、`required_test_scopes=("target","boundary","regression")`）要求非产物源码改动且各必需范围最新测试 `passed` 且 `source_digest` 等于当前源码摘要。配置 `require_source_change=False` 与 `artifact_terms` 支持代码理解任务：不强制改源码，但要求产物包含指定的源码依据关键词并通过必需测试范围。`final_answer` 先经 `Gate.evaluate` 再经 `CompletionContract`，通过才迁移 `completed`。
- **全链路审计串联**：
  - `AuditLog.record` 为每条记录分配日志内连续递增的 `seq`、写入 `run_id` 与 `trace_id`、`tool_call_id`、`phase`、`rule`、`decision`、`actor`，把全部非 `hash` 字段计入 SHA-256 哈希链（含 `prev_hash`），追加写并 `fsync`。
  - `AuditPhase` 除 `start`、`gate`、`approval`、`intent`、`execute`、`complete`、`model`、`recovery`、`stop` 外，包含三类关联事件：
    - `sandbox`：Gate 实际执行了路径/命令边界检查的调用（`Decision.sandbox_checked=True`），在 `_audit_gate` 中记录检查结果（通过为 `decision="allow"`、`rule` 为 `path_boundary` 或 `command_policy`；违规为 `decision="deny"`、`rule` 为 `path_escape`/`protected_path`/`command_not_allowed` 等具体规则）。schema 拒绝与未知工具未进入沙箱检查，不虚报沙箱事件。
    - `state`：`state.py` 的 `transition` 每次合法状态迁移写入 `from_status`、`to_status`；`start` 也从 `created` 经 `transition` 到 `running`。
    - `checkpoint`：`harness.py` 内所有 `checkpoints.save` 统一收口在 `_save_checkpoint`（先落盘 Checkpoint 文件成功后再写审计，记录 `checkpoint_file`、`status`、`step_index`），审批消费另记 `approval_consumed`。
- **写意图与恢复**：`write_file`、`apply_patch`、`run_tests`、`run_command` 执行前先持久化 `WriteIntent` 与 `intent` 审计及 Checkpoint，完成后清除。`load` 与恢复 `run` 先检查 `pending_write`（存在则以 `WRITE_INTENT_PENDING` 停止，不重放写），再核对 `workspace_digest`（外部改变以 `WORKSPACE_CHANGED` 停止）。恢复时用 `model_history` 经 `restore_agent_memory` 重建 `agent.memory.steps`，预算上限与已耗步数、调用次数、活跃时间、Token 一并续接。

## 验收对照（要求、测试函数与运行产物证据）

| 中文要求 | 测试证据（文件::测试函数） | 运行产物证据 |
|---|---|---|
| 源码与产物写入统一经人工审批，产物批准后才落盘 | `test_gate.py::test_gate_requires_approval_for_both_source_and_artifact_writes`；`test_harness_loop.py::test_full_business_repair_pauses_for_approval_and_completes_with_fresh_tests`（显式断言 `c_report` 暂停时 `report.md` 不存在、`decide` 后仍未落盘、下次 `run` 后落盘）；`test_state_checkpoint.py::test_independent_process_approved_write_runs_once_and_completes` | `artifacts/demo_resume.json` 的 `artifact_write_approval`（`report_exists_before_approval=false`、`report_exists_after_approval=true`、暂停/决定/执行在不同 pid 进程）；`artifacts/worker_artifact_pause.txt`、`worker_artifact_decide.txt` |
| 审批绑定独立运行编号 `run_id` 的签发、持久化、校验与一次性消费 | `test_gate.py::test_approval_bound_to_task_tool_call_args_expiry_and_decided_once`、`test_gate.py::test_approval_cross_process_binding_decision_and_single_consume`、`test_gate.py::test_persisted_approval_json_and_cross_run_token_reuse_rejected`（相同任务文本不同 run 拒绝） | `artifacts/demo_resume.json` 的 `run_id_consistent_across_processes=true`、审批记录的 `run_id`；`demo_audit.jsonl` 中 `approval_consumed` 记录 |
| 边界检查、状态迁移与 Checkpoint 保存审计串联 | `test_harness_loop.py::test_full_run_audit_links_sandbox_state_and_checkpoints_in_order`（核对哈希链、`seq` 1..N 连续、`run_id` 一致、`a_patch` 各阶段顺序、状态迁移序列与每段迁移间的 checkpoint 保存审计）；`test_audit.py::test_cross_process_audit_append_keeps_hash_chain` | `artifacts/demo_audit.jsonl`（含 `sandbox`、`state`、`checkpoint` 阶段记录，末态 `completed`）；`artifacts/demo_run.json` 的 `linkage_checks` |
| 代码理解正常完成的 Fake Model 独立集成 | `test_harness_loop.py::test_code_understanding_completes_via_fake_model_with_grounded_artifact`（读源码→回归测试取证→空泛报告审批落盘后 final 被拒→有源码依据报告覆盖前也需审批→最终 `completed`，断言模型上下文含真实源码行且源码未改） | 测试内真实 `ToolCallingAgent` 循环与完成契约判定（不依赖外部文件） |
| 子进程凭据环境过滤确定性断言（非恒真） | `test_sandbox.py::test_subprocess_environment_filters_parent_credentials_with_non_tautology_control`（父进程注入 5 个假凭据：先验证直接传全量 `os.environ` 时探针测试失败，再验证 `run_command` 与 `run_tests` 子进程通过且凭据值不出现在输出与审计中） | 测试输出与审计均不含 canary 凭据值；`pytest -q` 结果见 `artifacts/pytest.txt` |
| 至少一次被拒绝调用且审计含 rule、decision、actor、toolCallId | `test_audit.py::test_toolcalling_agent_original_ids_flow_to_gate_and_audit` | `artifacts/demo_audit.jsonl` 中 `phase="gate"`、`tool_call_id="w_deny_env"`、`rule="protected_path"`、`decision="deny"`、`actor="system"`；对应 `sandbox` 阶段 `decision="deny"` 记录 |
| 完整任务关联门禁、沙箱、状态、审批与执行结果 | `test_harness_loop.py::test_full_business_repair_pauses_for_approval_and_completes_with_fresh_tests` | `artifacts/demo_run.json` 的 `steps` 与 `artifacts/demo_audit.jsonl`（共用 `trace_id`/`run_id` 与原始 `tool_call_id`） |
| `final_answer` 经门禁与完成契约、旧测试证据失效须重跑 | `test_completion.py::test_final_answer_without_deliverables_via_real_agent_cannot_enter_completed`、`test_harness_loop.py::test_stale_evidence_rejected_then_rerun_current_source_allows_completion` | `artifacts/demo_scenarios.json` 第 1、2 项（`completion_rejected`） |
| 最大轮数与预算以明确 StopReason 停止 | `test_harness_loop.py::test_budget_limits_stop_with_explicit_reasons` | `artifacts/demo_scenarios.json` 第 3、4 项（`max_steps`、`max_tool_calls`），测试另覆盖 `max_time_budget`、`max_token_budget` |
| 敏感路径统一拦截、完整命令约束、进程组终止与取消、截断标识 | `test_gate.py::test_gate_and_workspace_share_sensitive_read_write_rules`、`test_sandbox.py::test_timeout_kills_entire_process_group_non_attack`、`test_sandbox.py::test_cancel_event_propagates_to_subprocess_and_marks_cancelled`、`test_sandbox.py::test_output_truncation_flag_marker_and_observation` | 非攻击性测试仅在临时目录生成睡眠/定时写标记子进程，验证超时无残留标记、取消标记与截断标识 |
| 写意图崩溃不重放与外部改工作区停止 | `test_state_checkpoint.py::test_independent_process_write_intent_crash_is_never_replayed`、`test_independent_process_external_workspace_change_stops` | `artifacts/demo_resume.json` 的 `write_intent_crash_no_blind_replay`（`returncode=23` 崩溃后新进程 `write_intent_pending` 停止且 `model_calls_made=0`）与 `external_workspace_change_stops` |

## 产物索引

- `artifacts/pytest.txt`：全量 `pytest -q` 实际输出（**66 passed**）。
- `artifacts/demo_run.json`、`artifacts/demo_audit.jsonl`：离线确定性 FakeModel 完整修复任务，跨五个独立子进程完成源码补丁与产物写入两次人工审批暂停、批准与恢复。
- `artifacts/demo_resume.json` 与 `artifacts/worker_*.txt`：5 个进程的 pid、`run_id` 一致性、预算与模型历史连续、补丁与报告各只执行一次、二次消费拒绝、崩溃写不重放与外部改工作区停止的证据。
- `artifacts/demo_scenarios.json`：无交付物声称完成、旧测试证据失效、最大轮数、最大工具调用数、连续重复动作五类停止结果。
- `artifacts/real_model_run.json`、`artifacts/real_model_audit.jsonl`：历史提交 `3fbfa67` 下 DeepSeek `deepseek-chat` 的真实运行记录。本次离线验收未调用付费模型接口重跑，未改写这两个文件；其中审批与审计字段对应 `3fbfa67` 的实现，不含当前版本的 `run_id` 审批字段与 `sandbox`/`state`/`checkpoint` 审计阶段。

## 边界

- 沙箱是路径规则、命令白名单、子进程环境白名单与独立进程组约束，不是容器或虚拟机隔离；`run_tests` 会执行工作区测试代码，完成契约通过 `forbid_test_changes` 与源码摘要核对降低测试篡改风险。
- 演示与测试中的「人工决定」由宿主进程调用 `decide` 写入，未接入外部人工审批 UI 或消息队列；跨进程恢复与审批文件共享同一文件系统上的 `.harness` 目录。
- 离线可重复验收以 `.venv/bin/python -m pytest -q`（66 passed）与 `.venv/bin/python scripts/demo.py` 为准。
