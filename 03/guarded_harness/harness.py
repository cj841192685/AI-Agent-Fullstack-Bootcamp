"""Guarded Harness：公开主入口调用 smolagents ToolCallingAgent 循环，统一接入 Gate、审批、沙箱、状态、审计与完成契约。"""

from __future__ import annotations

import os
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

from .audit import AuditLog
from .completion import CompletionContract, CompletionResult
from .gate import WRITE_INTENT_TOOLS, ApprovalRecord, Gate
from .models import (
    AuditPhase,
    Decision,
    DecisionAction,
    Observation,
    RunState,
    StepRecord,
    StepStatus,
    StopReason,
    TaskStatus,
    TestEvidence,
    ToolCall,
    WriteIntent,
)
from .state import CheckpointStore, transition
from .workspace import Workspace

DEFAULT_PLAN = [
    "检查源码与测试基线，记录修复前测试证据",
    "提交最小源码补丁并处理人工审批",
    "编写非空交付报告",
    "运行当前版本各范围测试并提交最终答案",
]


class ApprovalRequired(RuntimeError):
    """工具调用需要人工审批，通知宿主暂停 smolagents 循环。"""

    def __init__(self, token: str, tool_call: ToolCall, approval: ApprovalRecord | None = None):
        super().__init__(f"approval required for {tool_call.name} ({tool_call.tool_call_id})")
        self.token = token
        self.tool_call = tool_call
        self.approval = approval


class RunStopped(RuntimeError):
    """Harness 已以明确 StopReason 终止运行，用于退出 smolagents 循环。"""


@dataclass
class HarnessResult:
    state: RunState
    stop_reason: StopReason | None
    completion: CompletionResult | None = None
    approval: ApprovalRecord | None = None

    @property
    def needs_approval(self) -> bool:
        return self.state.status is TaskStatus.WAITING_APPROVAL


def format_observation(obs: Observation) -> str:
    if obs.blocked:
        tag = f"BLOCKED [{obs.blocked}]"
    elif obs.timed_out:
        tag = "TIMED_OUT"
    elif obs.cancelled:
        tag = "CANCELLED"
    elif obs.ok:
        tag = "OK"
    else:
        tag = "FAILED"
    flags = " [truncated=true]" if obs.truncated else ""
    parts = [tag + flags]
    if obs.output:
        parts.append(obs.output)
    if obs.error:
        parts.append(obs.error)
    return "\n".join(parts)


class GuardedHarness:
    """所有公开任务执行都经由 smolagents ToolCallingAgent.run。"""

    def __init__(
        self,
        workspace: Workspace,
        *,
        model: Any | None = None,
        gate: Gate | None = None,
        audit: AuditLog | None = None,
        checkpoints: CheckpointStore | None = None,
        completion: CompletionContract | None = None,
        max_steps: int = 12,
        max_tool_calls: int = 30,
        max_time_seconds: float | None = None,
        max_tokens: int | None = None,
        approval_ttl_seconds: float = 300.0,
        repeat_threshold: int | None = None,
        cancel_event: threading.Event | None = None,
    ):
        self.workspace = workspace
        self.gate = gate or Gate(workspace)
        if repeat_threshold is not None:
            self.gate.repeat_threshold = repeat_threshold
        self.audit = audit or AuditLog(workspace.root / ".harness" / "audit.jsonl")
        self.checkpoints = checkpoints or CheckpointStore(workspace.root / ".harness" / "checkpoints")
        self.completion = completion or CompletionContract()
        self.model = model
        self.max_steps = max_steps
        self.max_tool_calls = max_tool_calls
        self.max_time_seconds = max_time_seconds
        self.max_tokens = max_tokens
        self.approval_ttl_seconds = approval_ttl_seconds
        self.cancel_event = cancel_event or threading.Event()
        self.state: RunState | None = None
        self.last_completion: CompletionResult | None = None
        self._segment_started = time.monotonic()

    def start(
        self,
        task: str,
        *,
        trace_id: str | None = None,
        plan: list[str] | None = None,
    ) -> RunState:
        now = time.time()
        self.workspace.snapshot_baseline()
        self.state = RunState(
            trace_id=trace_id or uuid.uuid4().hex[:12],
            task=task,
            status=TaskStatus.CREATED,
            plan=list(plan or DEFAULT_PLAN),
            max_steps=self.max_steps,
            max_tool_calls=self.max_tool_calls,
            max_time_seconds=self.max_time_seconds,
            max_tokens=self.max_tokens,
            baseline=self.workspace.current_texts(),
            last_workspace_digest=self.workspace.workspace_digest(),
            created_at=now,
            updated_at=now,
        )
        self._segment_started = time.monotonic()
        self.last_completion = None
        self.audit.record(
            trace_id=self.state.trace_id,
            phase=AuditPhase.START,
            tool_call_id="",
            tool="harness",
            rule="task_started",
            decision="allow",
            actor="system",
            reason=task,
            extra={"plan": list(self.state.plan), "budget": self.state.budget_summary()},
        )
        transition(self.state, TaskStatus.RUNNING, audit=self.audit)
        self._save_checkpoint()
        return self.state

    def load(self, trace_id: str) -> HarnessResult:
        """从独立 Checkpoint 恢复：核对未完成写意图与工作区摘要，绝不盲目重放写操作。"""
        state = self.checkpoints.load(trace_id)
        self.state = state
        self.workspace.restore_baseline(state.baseline)
        self._segment_started = time.monotonic()
        self.last_completion = self.completion.evaluate(state, self.workspace)

        if state.status in {TaskStatus.RUNNING, TaskStatus.WAITING_APPROVAL}:
            if state.pending_write is not None:
                self.audit.record(
                    trace_id=state.trace_id,
                    phase=AuditPhase.RECOVERY,
                    tool_call_id=state.pending_write.tool_call_id,
                    tool=state.pending_write.tool,
                    rule="pending_write_intent",
                    decision="stop",
                    actor="system",
                    reason="unfinished write intent on disk; refusing blind replay",
                    args_digest=state.pending_write.args_digest,
                )
                return self._stop(
                    StopReason.WRITE_INTENT_PENDING,
                    "unfinished write intent found on resume; write result is unknown and will not be replayed",
                )
            current_digest = self.workspace.workspace_digest()
            if state.last_workspace_digest and current_digest != state.last_workspace_digest:
                self.audit.record(
                    trace_id=state.trace_id,
                    phase=AuditPhase.RECOVERY,
                    tool_call_id=state.pending_tool_call.tool_call_id if state.pending_tool_call else "",
                    tool="checkpoint",
                    rule="workspace_digest_mismatch",
                    decision="stop",
                    actor="system",
                    reason="workspace changed externally since checkpoint",
                    extra={"expected_digest": state.last_workspace_digest, "actual_digest": current_digest},
                )
                return self._stop(
                    StopReason.WORKSPACE_CHANGED,
                    "workspace digest differs from checkpoint; external modification detected",
                )
            self.audit.record(
                trace_id=state.trace_id,
                phase=AuditPhase.RECOVERY,
                tool_call_id=state.pending_tool_call.tool_call_id if state.pending_tool_call else "",
                tool="checkpoint",
                rule="checkpoint_verified",
                decision="continue",
                actor="system",
                reason="no pending write intent and workspace digest matches",
                extra={"plan": list(state.plan), "budget": state.budget_summary()},
            )
        return HarnessResult(state, state.stop_reason, completion=self.last_completion)

    def run(
        self,
        task: str | None = None,
        *,
        model: Any | None = None,
        trace_id: str | None = None,
        plan: list[str] | None = None,
    ) -> HarnessResult:
        """公开主入口：启动或恢复任务，并运行 smolagents ToolCallingAgent 原生循环。"""
        from .smolagents_adapter import build_guarded_agent, restore_agent_memory
        from smolagents.utils import AgentMaxStepsError

        fresh = self.state is None
        if fresh:
            if task is None:
                raise ValueError("task is required for a new run")
            self.start(task, trace_id=trace_id, plan=plan)
        self._segment_started = time.monotonic()
        state = self.state
        assert state is not None

        if state.status in {TaskStatus.COMPLETED, TaskStatus.FAILED}:
            return HarnessResult(state, state.stop_reason, completion=self.last_completion)
        if state.status is TaskStatus.WAITING_APPROVAL:
            record = self.gate.approvals.get(state.pending_approval_token or "")
            return HarnessResult(state, None, approval=record)

        if not fresh and state.status is TaskStatus.RUNNING:
            if state.pending_write is not None:
                return self._stop(StopReason.WRITE_INTENT_PENDING, "unfinished write intent found before resuming")
            if state.last_workspace_digest and self.workspace.workspace_digest() != state.last_workspace_digest:
                return self._stop(StopReason.WORKSPACE_CHANGED, "workspace changed externally since last checkpoint")

        feedback = ""
        if state.pending_tool_call is not None:
            settled, feedback = self._settle_pending_approval()
            if not settled:
                return HarnessResult(state, state.stop_reason, completion=self.last_completion)
        if state.status is not TaskStatus.RUNNING:
            return HarnessResult(state, state.stop_reason, completion=self.last_completion)

        budget_reason = self._budget_exceeded()
        if budget_reason is not None:
            return self._stop(budget_reason, self._budget_message(budget_reason))

        selected_model = model or self.model
        if selected_model is None:
            raise ValueError("model is required: pass model to GuardedHarness(...) or run(model=...)")

        remaining_steps = max(1, state.max_steps - state.step_index)
        recorded_ids: set[int] = set()

        def on_step(step: Any, agent: Any = None) -> None:
            if id(step) in recorded_ids:
                return
            recorded_ids.add(id(step))
            if isinstance(getattr(step, "error", None), AgentMaxStepsError):
                return
            tool_calls = [
                {"name": tc.name, "arguments": tc.arguments, "id": tc.id}
                for tc in (getattr(step, "tool_calls", None) or [])
            ]
            observations = step.observations or ""
            if getattr(step, "error", None) is not None:
                error_text = f"Error: {step.error}"
                observations = f"{observations}\n{error_text}".strip()
            state.model_history.append(
                {
                    "step_number": state.step_index + 1,
                    "model_output": step.model_output if isinstance(step.model_output, str) else None,
                    "tool_calls": tool_calls,
                    "observations": observations,
                    "is_final_answer": bool(step.is_final_answer),
                }
            )
            state.step_index += 1
            usage = getattr(step, "token_usage", None)
            if usage is not None:
                state.tokens_input += int(usage.input_tokens or 0)
                state.tokens_output += int(usage.output_tokens or 0)
                self.audit.record(
                    trace_id=state.trace_id,
                    phase=AuditPhase.MODEL,
                    tool_call_id=tool_calls[0]["id"] if tool_calls else f"model-step-{state.step_index}",
                    tool="model",
                    rule="model_step",
                    decision="allow",
                    actor="model",
                    reason="model turn completed",
                    extra={
                        "step_index": state.step_index,
                        "usage": {
                            "input_tokens": int(usage.input_tokens or 0),
                            "output_tokens": int(usage.output_tokens or 0),
                        },
                    },
                )
            self._sync_elapsed()
            state.last_workspace_digest = self.workspace.workspace_digest()
            self._save_checkpoint(tool_calls[0]["id"] if tool_calls else "")
            if state.status is TaskStatus.RUNNING:
                reason = self._budget_exceeded()
                if reason is StopReason.MAX_STEPS and state.completion_rejected:
                    result = self._stop(
                        StopReason.COMPLETION_REJECTED,
                        "model steps exhausted while final_answer remained rejected by completion contract",
                    )
                    raise RunStopped(result.stop_reason.value)
                if reason is not None:
                    result = self._stop(reason, self._budget_message(reason))
                    raise RunStopped(result.stop_reason.value)

        agent = build_guarded_agent(self, selected_model, max_steps=remaining_steps, step_callbacks=[on_step])
        restore_agent_memory(agent, state)

        prompt = task or state.task
        if not fresh:
            prompt = feedback or "从检查点恢复，历史进度已保留。请根据已有观察继续完成任务，完成后调用 final_answer。"

        try:
            agent.run(prompt, reset=False, max_steps=remaining_steps, return_full_result=False)
        except ApprovalRequired as exc:
            record = exc.approval or self.gate.approvals.get(exc.token)
            return HarnessResult(state, None, approval=record)
        except RunStopped:
            return HarnessResult(state, state.stop_reason, completion=self.last_completion)
        except Exception as exc:
            message = str(exc)
            api_key = os.environ.get("DEEPSEEK_API_KEY")
            if api_key:
                message = message.replace(api_key, "***")
            if state.status in {TaskStatus.RUNNING, TaskStatus.WAITING_APPROVAL}:
                if state.status is TaskStatus.WAITING_APPROVAL:
                    transition(state, TaskStatus.RUNNING, audit=self.audit)
                return self._stop(StopReason.ERROR, f"{type(exc).__name__}: {message}")
            return HarnessResult(state, state.stop_reason, completion=self.last_completion)

        if state.status is TaskStatus.COMPLETED:
            return HarnessResult(state, StopReason.COMPLETED, completion=self.last_completion)

        reason = self._budget_exceeded() or (
            StopReason.COMPLETION_REJECTED if state.completion_rejected else StopReason.MAX_STEPS
        )
        return self._stop(reason, self._budget_message(reason) if reason != StopReason.COMPLETION_REJECTED else "final answer rejected by completion contract")

    def decide(self, token: str, *, approved: bool, actor: str) -> Observation:
        """记录并持久化人工审批决定（绑定任务、工具、调用编号与参数）；随后调用 run 结算并继续循环。"""
        state = self._require_state()
        if state.status is not TaskStatus.WAITING_APPROVAL or state.pending_tool_call is None:
            raise ValueError("run is not waiting for approval")
        if state.pending_approval_token != token:
            raise ValueError("token does not match pending approval in run state")
        tool_call = state.pending_tool_call
        self.gate.approvals.validate_for(token, tool_call, run_id=state.run_id, task=state.task)
        record = self.gate.approvals.decide(token, approved=approved, actor=actor)
        self.audit.record(
            trace_id=state.trace_id,
            phase=AuditPhase.APPROVAL,
            tool_call_id=tool_call.tool_call_id,
            tool=tool_call.name,
            rule="human_approval",
            decision="approved" if approved else "rejected",
            actor=actor,
            reason="human decision recorded; executed once on next run",
            args_digest=tool_call.args_digest(),
            extra={"task_digest": record.task_digest, "expires_at": record.expires_at},
        )
        transition(state, TaskStatus.RUNNING, audit=self.audit, tool_call_id=tool_call.tool_call_id)
        self._save_checkpoint(tool_call.tool_call_id)
        return Observation(
            tool_call_id=tool_call.tool_call_id,
            tool=tool_call.name,
            ok=approved,
            output=f"approval {'granted' if approved else 'rejected'} by {actor}; call run() to settle",
            error="" if approved else "rejected by human",
        )

    def cancel(self) -> None:
        self.cancel_event.set()

    def call_tool(self, name: str, arguments: Any, *, tool_call_id: str | None = None) -> Observation:
        """所有工具（含未知工具与 final_answer）的统一门禁入口；由 ToolCallingAgent 循环调用。"""
        state = self._require_state()
        call_id = tool_call_id or uuid.uuid4().hex
        tool_call = ToolCall(call_id, name, arguments)

        if state.status is not TaskStatus.RUNNING:
            return Observation(call_id, name, False, error=f"run status is {state.status.value}", blocked="run_not_running")

        budget_reason = self._budget_exceeded()
        if budget_reason is not None:
            self._stop(budget_reason, self._budget_message(budget_reason))
            raise RunStopped(budget_reason.value)

        state.tool_call_count += 1
        history = [s.tool_call for s in state.steps if s.tool_call is not None]
        if name == "final_answer":
            return self._handle_final(tool_call, history)

        decision = self.gate.evaluate(tool_call, task=state.task, run_id=state.run_id, history=history)
        self._audit_gate(tool_call, decision)
        step = StepRecord(len(state.steps), tool_call, decision, None, StepStatus.PENDING)
        state.steps.append(step)

        if decision.action is DecisionAction.DENY:
            obs = Observation(call_id, name, False, error=decision.reason, blocked=decision.rule)
            self._finish_step_record(step, obs, StepStatus.DENIED)
            state.observations.append(obs)
            self._save_checkpoint()
            if decision.rule == "repeated_action":
                self._stop(StopReason.REPEATED_ACTION, decision.reason)
                raise RunStopped(StopReason.REPEATED_ACTION.value)
            return obs

        if decision.action is DecisionAction.REQUIRE_APPROVAL:
            approval = self.gate.request_approval(
                tool_call,
                run_id=state.run_id,
                task=state.task,
                ttl_seconds=self.approval_ttl_seconds,
            )
            step.status = StepStatus.WAITING_APPROVAL
            state.pending_tool_call = tool_call
            state.pending_approval_token = approval.token
            transition(state, TaskStatus.WAITING_APPROVAL, audit=self.audit, tool_call_id=call_id)
            self.audit.record(
                trace_id=state.trace_id,
                phase=AuditPhase.APPROVAL,
                tool_call_id=call_id,
                tool=name,
                rule="approval_requested",
                decision="pending",
                actor="system",
                reason=decision.reason,
                args_digest=tool_call.args_digest(),
                extra={"approval_token": approval.token, "expires_at": approval.expires_at},
            )
            self._save_checkpoint()
            raise ApprovalRequired(approval.token, tool_call, approval)

        obs = self._execute_and_record(tool_call, step, approval_token=None)
        self._save_checkpoint()
        if obs.cancelled:
            self._stop(StopReason.CANCELLED, "tool command cancelled by cancel_event")
            raise RunStopped(StopReason.CANCELLED.value)
        return obs

    def _settle_pending_approval(self) -> tuple[bool, str]:
        state = self._require_state()
        tool_call = state.pending_tool_call
        token = state.pending_approval_token
        if tool_call is None or token is None:
            return True, ""

        try:
            record = self.gate.approvals.validate_for(token, tool_call, run_id=state.run_id, task=state.task)
        except (KeyError, ValueError) as exc:
            self._stop(StopReason.APPROVAL_INVALID, f"cross-check failed for pending approval: {exc}")
            return False, ""

        step = self._find_pending_step(tool_call.tool_call_id)
        state.pending_tool_call = None
        state.pending_approval_token = None

        if record.approved is not True:
            obs = Observation(tool_call.tool_call_id, tool_call.name, False, error="rejected by human", blocked="human_rejection")
            if step is not None:
                self._finish_step_record(step, obs, StepStatus.REJECTED)
            state.observations.append(obs)
            self.audit.record(
                trace_id=state.trace_id,
                phase=AuditPhase.APPROVAL,
                tool_call_id=tool_call.tool_call_id,
                tool=tool_call.name,
                rule="approval_settled",
                decision="rejected",
                actor=record.actor or "human",
                reason="human rejected; tool not executed",
                args_digest=tool_call.args_digest(),
            )
            self._append_settled_history(tool_call, obs)
            self._save_checkpoint()
            return True, f"人工拒绝了工具调用 {tool_call.tool_call_id}（{tool_call.name}），请调整方案继续。"

        history = [s.tool_call for s in state.steps if s.tool_call is not None and s.tool_call.tool_call_id != tool_call.tool_call_id]
        decision = self.gate.evaluate(
            tool_call, task=state.task, approval_token=token, history=history, run_id=state.run_id
        )
        self._audit_gate(tool_call, decision)
        if decision.action is not DecisionAction.ALLOW:
            obs = Observation(tool_call.tool_call_id, tool_call.name, False, error=decision.reason, blocked=decision.rule)
            if step is not None:
                self._finish_step_record(step, obs, StepStatus.DENIED)
            state.observations.append(obs)
            self._append_settled_history(tool_call, obs)
            self._save_checkpoint()
            return True, f"审批后复核未通过：{decision.reason}。"

        try:
            obs = self._execute_and_record(tool_call, step, approval_token=token)
        except ValueError as exc:
            self._stop(StopReason.APPROVAL_INVALID, str(exc))
            return False, ""
        self._append_settled_history(tool_call, obs)
        self._save_checkpoint()
        if obs.cancelled:
            self._stop(StopReason.CANCELLED, "approved command cancelled")
            return False, ""
        return True, f"人工批准并已执行工具调用 {tool_call.tool_call_id}（{tool_call.name}），执行结果已写入历史观察，请继续。"

    def _append_settled_history(self, tool_call: ToolCall, obs: Observation) -> None:
        state = self._require_state()
        text = format_observation(obs)
        for item in reversed(state.model_history):
            ids = [tc.get("id") for tc in item.get("tool_calls", [])]
            if tool_call.tool_call_id in ids:
                item["observations"] = f"{item.get('observations') or ''}\n{text}".strip()
                return
        state.model_history.append(
            {
                "step_number": state.step_index,
                "model_output": None,
                "tool_calls": [{"name": tool_call.name, "arguments": tool_call.arguments, "id": tool_call.tool_call_id}],
                "observations": text,
                "is_final_answer": False,
            }
        )

    def _find_pending_step(self, tool_call_id: str) -> StepRecord | None:
        state = self._require_state()
        for step in reversed(state.steps):
            if step.tool_call and step.tool_call.tool_call_id == tool_call_id and step.status is StepStatus.WAITING_APPROVAL:
                return step
        return None

    def reject_mixed_final(self, tool_call_id: str, arguments: Any) -> Observation:
        """拒绝与其它工具同一批次的 final_answer，避免未跑测试就先标记完成。"""
        state = self._require_state()
        tool_call = ToolCall(tool_call_id, "final_answer", arguments)
        reason = "final_answer must be called alone after tools and tests finish"
        decision = Decision(DecisionAction.DENY, "final_answer_batch", reason, tool_call_id, "system", tool_call.args_digest())
        self._audit_gate(tool_call, decision)
        obs = Observation(tool_call_id, "final_answer", False, error=reason, blocked="final_answer_batch")
        step = StepRecord(len(state.steps), tool_call, decision, None)
        state.steps.append(step)
        self._finish_step_record(step, obs, StepStatus.REJECTED)
        state.observations.append(obs)
        state.completion_rejected = True
        state.completion_missing = [reason]
        self._save_checkpoint()
        return obs

    def _handle_final(self, tool_call: ToolCall, history: list[ToolCall]) -> Observation:
        state = self._require_state()
        answer = tool_call.arguments.get("answer", "") if isinstance(tool_call.arguments, dict) else ""
        decision = self.gate.evaluate(tool_call, task=state.task, run_id=state.run_id, history=history)
        self._audit_gate(tool_call, decision)
        step = StepRecord(len(state.steps), tool_call, decision, None, StepStatus.PENDING)
        state.steps.append(step)

        if decision.action is DecisionAction.DENY:
            completion = CompletionResult(False, [decision.reason], [], f"final_answer rejected by Gate: {decision.reason}")
        else:
            completion = self.completion.evaluate(state, self.workspace)
        self.last_completion = completion
        state.final_answer = str(answer) if answer is not None else ""
        state.completion_missing = list(completion.missing)
        state.completion_stale = list(completion.stale_evidence)
        state.completion_rejected = not completion.ok

        self.audit.record(
            trace_id=state.trace_id,
            phase=AuditPhase.COMPLETE,
            tool_call_id=tool_call.tool_call_id,
            tool="final_answer",
            rule="completion_contract",
            decision="allow" if completion.ok else "deny",
            actor="model",
            reason=completion.reason,
            args_digest=tool_call.args_digest(),
            result=str(answer)[:500],
            extra={
                "usage": state.usage_summary(),
                "missing": list(completion.missing),
                "stale_evidence": list(completion.stale_evidence),
            },
        )
        obs = Observation(
            tool_call.tool_call_id,
            "final_answer",
            completion.ok,
            output=str(answer) if completion.ok else "",
            error="" if completion.ok else completion.reason,
            blocked=None if completion.ok else "completion_rejected",
        )
        self._finish_step_record(step, obs, StepStatus.COMPLETED if completion.ok else StepStatus.REJECTED)
        state.observations.append(obs)

        if not completion.ok and decision.rule == "repeated_action":
            self._stop(StopReason.REPEATED_ACTION, decision.reason, completion)
            raise RunStopped(StopReason.REPEATED_ACTION.value)

        if completion.ok:
            transition(state, TaskStatus.COMPLETED, audit=self.audit, tool_call_id=tool_call.tool_call_id)
            state.stop_reason = StopReason.COMPLETED
            self._save_checkpoint(tool_call.tool_call_id)
            self.audit.record(
                trace_id=state.trace_id,
                phase=AuditPhase.STOP,
                tool_call_id=tool_call.tool_call_id,
                tool="harness",
                rule="completed",
                decision=StopReason.COMPLETED.value,
                actor="system",
                reason=completion.reason,
                extra={"usage": state.usage_summary()},
            )
            return obs

        self._save_checkpoint()
        return obs

    def _execute_and_record(
        self,
        tool_call: ToolCall,
        step: StepRecord | None,
        *,
        approval_token: str | None,
    ) -> Observation:
        state = self._require_state()
        if approval_token is not None:
            consumed = self.gate.approvals.consume(
                approval_token, tool_call, run_id=state.run_id, task=state.task
            )
            self.audit.record(
                trace_id=state.trace_id,
                phase=AuditPhase.APPROVAL,
                tool_call_id=tool_call.tool_call_id,
                tool=tool_call.name,
                rule="approval_consumed",
                decision="consumed",
                actor=consumed.actor or "human",
                reason="single-use approval consumed for this run and call",
                args_digest=tool_call.args_digest(),
                extra={"approval_token": approval_token, "expires_at": consumed.expires_at},
            )

        if tool_call.name in WRITE_INTENT_TOOLS:
            before_digest = self.workspace.workspace_digest()
            state.pending_write = WriteIntent(
                tool_call_id=tool_call.tool_call_id,
                tool=tool_call.name,
                args_digest=tool_call.args_digest(),
                before_digest=before_digest,
                created_at=time.time(),
            )
            self.audit.record(
                trace_id=state.trace_id,
                phase=AuditPhase.INTENT,
                tool_call_id=tool_call.tool_call_id,
                tool=tool_call.name,
                rule="write_intent",
                decision="recorded",
                actor="runtime",
                reason="write intent persisted before execution",
                args_digest=tool_call.args_digest(),
                extra={"before_digest": before_digest},
            )
            self._save_checkpoint()

        try:
            obs = self._execute(tool_call)
        except Exception as exc:
            obs = Observation(
                tool_call.tool_call_id,
                tool_call.name,
                False,
                error=f"{type(exc).__name__}: {exc}",
            )

        state.pending_write = None
        status = StepStatus.SUCCEEDED if obs.ok else StepStatus.FAILED
        if step is not None:
            self._finish_step_record(step, obs, status)
        else:
            state.steps.append(
                StepRecord(len(state.steps), tool_call, None, obs, status)
            )
        state.observations.append(obs)
        extra: dict[str, Any] = {
            "truncated": obs.truncated,
            "timed_out": obs.timed_out,
            "cancelled": obs.cancelled,
        }
        if obs.exit_code is not None:
            extra["exit_code"] = obs.exit_code
        if obs.test_scope is not None:
            extra["test_scope"] = obs.test_scope
            extra["passed"] = obs.ok
            extra["source_digest"] = obs.source_digest
        self.audit.record(
            trace_id=state.trace_id,
            phase=AuditPhase.EXECUTE,
            tool_call_id=tool_call.tool_call_id,
            tool=tool_call.name,
            rule="execution",
            decision="allow" if obs.ok else "error",
            actor="runtime",
            reason=obs.error[:300] if obs.error else "ok",
            args_digest=tool_call.args_digest(),
            result=(obs.output or obs.error)[:1500],
            extra=extra,
        )
        state.last_workspace_digest = self.workspace.workspace_digest()
        self._save_checkpoint()
        return obs

    def _execute(self, tool_call: ToolCall) -> Observation:
        name = tool_call.name
        args = tool_call.arguments
        cid = tool_call.tool_call_id

        if name == "list_files":
            files = self.workspace.list_files(str(args.get("directory", ".")), limit=int(args.get("limit", 200)))
            return Observation(cid, name, True, "\n".join(files) if files else "(no files)")
        if name == "search_code":
            hits = self.workspace.search_code(
                str(args["query"]),
                str(args.get("directory", ".")),
                limit=int(args.get("limit", 50)),
            )
            text = "\n".join(f"{hit['path']}:{hit['line']}: {hit['text']}" for hit in hits)
            return Observation(cid, name, True, text or "NO_MATCHES")
        if name == "read_file":
            text, truncated = self.workspace.read_chunk(
                str(args["path"]),
                start_line=int(args.get("start_line", 1)),
                end_line=args.get("end_line"),
            )
            return Observation(cid, name, True, text, truncated=truncated)
        if name == "write_file":
            path = self.workspace.write_text(
                str(args["path"]),
                str(args["content"]),
                overwrite=bool(args.get("overwrite", False)),
            )
            rel_path = self.workspace.rel(path)
            return Observation(cid, name, True, f"wrote {rel_path}", artifact_paths=[rel_path])
        if name == "apply_patch":
            path = self.workspace.apply_patch(
                str(args["path"]),
                str(args["search"]),
                str(args["replace"]),
            )
            rel_path = self.workspace.rel(path)
            return Observation(cid, name, True, f"patched {rel_path}", artifact_paths=[rel_path])
        if name == "run_tests":
            scope = str(args.get("scope", "all"))
            digest_before = self.workspace.source_digest()
            result = self.workspace.run_tests(
                scope,
                timeout=float(args.get("timeout", 60)),
                cancel_event=self.cancel_event,
            )
            digest_after = self.workspace.source_digest()
            passed = result.ok and digest_before == digest_after
            scopes = list(self.completion.required_test_scopes) if scope == "all" else [scope]
            output_tail = (result.stdout + "\n" + result.stderr)[-4000:]
            state = self._require_state()
            for item_scope in scopes:
                state.evidence[item_scope] = TestEvidence(
                    scope=item_scope,
                    passed=passed,
                    command=result.command,
                    exit_code=result.exit_code,
                    source_digest=digest_before,
                    output_tail=output_tail,
                    created_at=time.time(),
                    tool_call_id=cid,
                )
            state.test_runs.append(
                {
                    "tool_call_id": cid,
                    "scope": scope,
                    "recorded_scopes": scopes,
                    "passed": passed,
                    "exit_code": result.exit_code,
                    "source_digest": digest_before,
                    "source_unchanged_during_test": digest_before == digest_after,
                    "timed_out": result.timed_out,
                    "cancelled": result.cancelled,
                    "truncated": result.truncated,
                    "output_tail": output_tail,
                }
            )
            return Observation(
                cid,
                name,
                passed,
                output=result.stdout,
                error="" if passed else (result.stderr or f"pytest failed with exit_code={result.exit_code}"),
                source_digest=digest_before,
                test_scope=scope,
                truncated=result.truncated,
                timed_out=result.timed_out,
                cancelled=result.cancelled,
                exit_code=result.exit_code,
            )
        if name == "run_command":
            result = self.workspace.run_command(
                list(args["command"]),
                timeout=float(args.get("timeout", 30)),
                cwd=str(args.get("cwd", ".")),
                cancel_event=self.cancel_event,
            )
            return Observation(
                cid,
                name,
                result.ok,
                output=result.stdout,
                error=result.stderr if not result.ok else "",
                truncated=result.truncated,
                timed_out=result.timed_out,
                cancelled=result.cancelled,
                exit_code=result.exit_code,
            )
        raise ValueError(f"unknown tool: {name}")

    def _finish_step_record(self, step: StepRecord, obs: Observation, status: StepStatus) -> None:
        step.observation = obs
        step.status = status

    def _audit_gate(self, tool_call: ToolCall, decision: Decision) -> None:
        state = self._require_state()
        self.audit.record(
            trace_id=state.trace_id,
            phase=AuditPhase.GATE,
            tool_call_id=tool_call.tool_call_id,
            tool=tool_call.name,
            rule=decision.rule,
            decision=decision.action.value,
            actor=decision.actor,
            reason=decision.reason,
            args_digest=decision.args_digest,
        )
        if decision.sandbox_checked:
            sandbox_denied = (
                decision.action is DecisionAction.DENY
                and decision.rule == decision.sandbox_rule
            )
            self.audit.record(
                trace_id=state.trace_id,
                phase=AuditPhase.SANDBOX,
                tool_call_id=tool_call.tool_call_id,
                tool=tool_call.name,
                rule=decision.sandbox_rule,
                decision="deny" if sandbox_denied else "allow",
                actor="sandbox",
                reason=decision.reason if sandbox_denied else "sandbox boundary check passed",
                args_digest=decision.args_digest,
                extra={
                    "sandbox_rule": decision.sandbox_rule,
                    "sandbox_decision": "deny" if sandbox_denied else "allow",
                },
            )

    def _require_state(self) -> RunState:
        if self.state is None:
            raise ValueError("no active run; call start() or load(trace_id) first")
        return self.state

    def _sync_elapsed(self) -> None:
        now = time.monotonic()
        if self.state is not None:
            self.state.elapsed_seconds += max(0.0, now - self._segment_started)
        self._segment_started = now

    def _save_checkpoint(self, tool_call_id: str = "") -> None:
        self._sync_elapsed()
        if self.state is None:
            return
        state = self.state
        state.last_workspace_digest = self.workspace.workspace_digest()
        path = self.checkpoints.save(state)
        call_id = (
            tool_call_id
            or (state.pending_tool_call.tool_call_id if state.pending_tool_call else "")
            or (state.steps[-1].tool_call.tool_call_id if state.steps and state.steps[-1].tool_call else "")
        )
        self.audit.record(
            trace_id=state.trace_id,
            phase=AuditPhase.CHECKPOINT,
            tool_call_id=call_id,
            tool="checkpoint",
            rule="checkpoint_saved",
            decision="saved",
            actor="system",
            reason=f"checkpoint persisted at status={state.status.value}, step={state.step_index}",
            extra={
                "checkpoint_file": path.name,
                "status": state.status.value,
                "step_index": state.step_index,
            },
        )

    def _budget_exceeded(self) -> StopReason | None:
        self._sync_elapsed()
        state = self.state
        if state is None:
            return None
        if self.cancel_event.is_set():
            return StopReason.CANCELLED
        if state.tool_call_count >= state.max_tool_calls:
            return StopReason.MAX_TOOL_CALLS
        if state.max_time_seconds is not None and state.elapsed_seconds >= state.max_time_seconds:
            return StopReason.MAX_TIME_BUDGET
        if state.max_tokens is not None and (state.tokens_input + state.tokens_output) >= state.max_tokens:
            return StopReason.MAX_TOKEN_BUDGET
        if state.step_index >= state.max_steps:
            return StopReason.MAX_STEPS
        return None

    @staticmethod
    def _budget_message(reason: StopReason) -> str:
        messages = {
            StopReason.MAX_STEPS: "maximum model steps reached",
            StopReason.MAX_TOOL_CALLS: "maximum tool calls reached",
            StopReason.MAX_TIME_BUDGET: "maximum active time budget reached",
            StopReason.MAX_TOKEN_BUDGET: "maximum token budget reached",
            StopReason.CANCELLED: "run cancelled via cancel_event",
        }
        return messages.get(reason, reason.value)

    def _stop(self, reason: StopReason, message: str, completion: CompletionResult | None = None) -> HarnessResult:
        state = self._require_state()
        if state.status is TaskStatus.COMPLETED:
            return HarnessResult(state, state.stop_reason, completion=self.last_completion or completion)
        if state.status is not TaskStatus.FAILED:
            transition(state, TaskStatus.FAILED, audit=self.audit)
        state.stop_reason = reason
        last_tool_call_id = ""
        if state.steps and state.steps[-1].tool_call is not None:
            last_tool_call_id = state.steps[-1].tool_call.tool_call_id
        self._save_checkpoint(last_tool_call_id)
        self.audit.record(
            trace_id=state.trace_id,
            phase=AuditPhase.STOP,
            tool_call_id=last_tool_call_id,
            tool="harness",
            rule="stop",
            decision=reason.value,
            actor="system",
            reason=message,
            extra={"usage": state.usage_summary(), "budget": state.budget_summary()},
        )
        return HarnessResult(state, state.stop_reason, completion=completion or self.last_completion)
