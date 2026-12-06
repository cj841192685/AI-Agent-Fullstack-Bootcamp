"""Guarded harness 主循环：propose → gate → execute → observe → checkpoint。"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from .audit import AuditLog
from .completion import CompletionContract, CompletionResult
from .gate import ApprovalRecord, Gate
from .models import (
    ActionKind,
    AgentAction,
    AuditPhase,
    DecisionAction,
    Observation,
    RunState,
    StepRecord,
    StepStatus,
    StopReason,
    TaskStatus,
    TestEvidence,
    ToolCall,
)
from .state import CheckpointStore, transition
from .workspace import Workspace


class Proposer(Protocol):
    def next(self, state: RunState) -> AgentAction: ...


class ScriptedProposer:
    """测试与演示用的确定性 proposer。"""

    def __init__(self, actions: list[AgentAction]):
        self.actions = list(actions)
        self.index = 0

    def next(self, state: RunState) -> AgentAction:
        if self.index >= len(self.actions):
            raise StopIteration
        action = self.actions[self.index]
        self.index += 1
        return action


@dataclass
class HarnessResult:
    state: RunState
    stop_reason: StopReason | None
    completion: CompletionResult | None = None
    approval: ApprovalRecord | None = None

    @property
    def needs_approval(self) -> bool:
        return self.state.status is TaskStatus.WAITING_APPROVAL


class ApprovalRequired(RuntimeError):
    def __init__(self, token: str, tool_call: ToolCall):
        super().__init__(f"approval required for {tool_call.name} ({tool_call.tool_call_id})")
        self.token = token
        self.tool_call = tool_call


class GuardedHarness:
    def __init__(
        self,
        workspace: Workspace,
        *,
        gate: Gate | None = None,
        audit: AuditLog | None = None,
        checkpoints: CheckpointStore | None = None,
        completion: CompletionContract | None = None,
        proposer: Proposer | None = None,
        max_steps: int = 12,
        max_tool_calls: int = 30,
        approval_ttl_seconds: float = 300.0,
    ):
        self.workspace = workspace
        self.gate = gate or Gate(workspace)
        self.audit = audit or AuditLog(workspace.root / ".harness" / "audit.jsonl")
        self.checkpoints = checkpoints or CheckpointStore(workspace.root / ".harness" / "checkpoints")
        self.completion = completion or CompletionContract()
        self.proposer = proposer or ScriptedProposer([])
        self.max_steps = max_steps
        self.max_tool_calls = max_tool_calls
        self.approval_ttl_seconds = approval_ttl_seconds
        self.state: RunState | None = None

    def start(self, task: str, *, trace_id: str | None = None) -> RunState:
        now = time.time()
        self.state = RunState(
            trace_id=trace_id or uuid.uuid4().hex[:12],
            task=task,
            status=TaskStatus.RUNNING,
            baseline=self.workspace.snapshot_baseline(),
            created_at=now,
            updated_at=now,
        )
        self.audit.record(
            trace_id=self.state.trace_id,
            phase=AuditPhase.START,
            tool_call_id="",
            tool="harness",
            rule="task_started",
            decision="allow",
            actor="system",
            reason=task,
        )
        self.checkpoints.save(self.state)
        return self.state

    def run(self, task: str | None = None, *, trace_id: str | None = None) -> HarnessResult:
        if self.state is None:
            if task is None:
                raise ValueError("task is required for a new run")
            self.start(task, trace_id=trace_id)
        return self._drive()

    def finish(self, answer: str) -> HarnessResult:
        """smolagents 适配层结束时，用完成契约判定模型答案。"""
        if self.state is None:
            raise ValueError("no active run")
        if self.state.status is not TaskStatus.RUNNING:
            raise ValueError(f"cannot finish from {self.state.status.value}")
        return self._handle_final(answer)

    def _drive(self) -> HarnessResult:
        while True:
            state = self.state
            if state.status in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.WAITING_APPROVAL}:
                return HarnessResult(state, state.stop_reason)
            if state.step_index >= self.max_steps:
                return self._stop(StopReason.MAX_STEPS, "max steps reached")
            if state.tool_call_count >= self.max_tool_calls:
                return self._stop(StopReason.MAX_TOOL_CALLS, "max tool calls reached")
            try:
                action = self.proposer.next(state)
            except StopIteration:
                return self._stop(StopReason.ERROR, "proposer has no further action")
            if action.kind is ActionKind.FINAL:
                return self._handle_final(action.final_answer or "")
            if action.tool_call is None:
                return self._stop(StopReason.ERROR, "tool action without tool call")
            result = self._handle_tool(action.tool_call)
            if result is not None:
                return result

    def _handle_final(self, answer: str) -> HarnessResult:
        state = self.state
        state.final_answer = answer
        completion = self.completion.evaluate(state, self.workspace)
        state.completion_missing = completion.missing + completion.stale_evidence
        self.audit.record(
            trace_id=state.trace_id,
            phase=AuditPhase.COMPLETE,
            tool_call_id=f"final-{state.step_index}",
            tool="final_answer",
            rule="completion_check",
            decision="allow" if completion.ok else "deny",
            actor="model",
            reason=completion.reason,
        )
        state.steps.append(
            StepRecord(
                index=state.step_index,
                tool_call=None,
                decision=None,
                observation=None,
                status=StepStatus.COMPLETED if completion.ok else StepStatus.REJECTED,
                note=completion.reason,
            )
        )
        state.step_index += 1
        if not completion.ok:
            return self._stop(StopReason.COMPLETION_REJECTED, completion.reason, completion)
        transition(state, TaskStatus.COMPLETED)
        state.stop_reason = StopReason.COMPLETED
        self.checkpoints.save(state)
        return HarnessResult(state, StopReason.COMPLETED, completion=completion)

    def _handle_tool(self, tool_call: ToolCall) -> HarnessResult | None:
        state = self.state
        state.tool_call_count += 1
        decision = self.gate.evaluate(tool_call)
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
        step = StepRecord(state.step_index, tool_call, decision, None, StepStatus.PENDING)
        state.steps.append(step)
        state.step_index += 1

        if decision.action is DecisionAction.DENY:
            observation = Observation(
                tool_call_id=tool_call.tool_call_id,
                tool=tool_call.name,
                ok=False,
                error=decision.reason,
                blocked=decision.rule,
            )
            step.observation = observation
            step.status = StepStatus.DENIED
            state.observations.append(observation)
            self.checkpoints.save(state)
            return None

        if decision.action is DecisionAction.REQUIRE_APPROVAL:
            approval = self.gate.request_approval(tool_call, ttl_seconds=self.approval_ttl_seconds)
            step.status = StepStatus.WAITING_APPROVAL
            state.pending_tool_call = tool_call
            state.pending_approval_token = approval.token
            transition(state, TaskStatus.WAITING_APPROVAL)
            self.checkpoints.save(state)
            return HarnessResult(state, None, approval=approval)

        return self._execute_and_record(tool_call, step)

    def _execute_and_record(self, tool_call: ToolCall, step: StepRecord) -> None:
        state = self.state
        try:
            observation = self._execute(tool_call)
        except Exception as exc:
            observation = Observation(
                tool_call_id=tool_call.tool_call_id,
                tool=tool_call.name,
                ok=False,
                error=f"{type(exc).__name__}: {exc}",
            )
        step.observation = observation
        step.status = StepStatus.SUCCEEDED if observation.ok else StepStatus.FAILED
        state.observations.append(observation)
        self.audit.record(
            trace_id=state.trace_id,
            phase=AuditPhase.EXECUTE,
            tool_call_id=tool_call.tool_call_id,
            tool=tool_call.name,
            rule="execution",
            decision="allow" if observation.ok else "error",
            actor="runtime",
            reason=observation.error or "ok",
            args_digest=tool_call.args_digest(),
            result=(observation.output or observation.error)[:1000],
        )
        self.checkpoints.save(state)

    def _execute(self, tool_call: ToolCall) -> Observation:
        name = tool_call.name
        args = tool_call.arguments
        if name == "list_files":
            files = self.workspace.list_files(str(args.get("directory", ".")), limit=int(args.get("limit", 200)))
            return Observation(tool_call.tool_call_id, name, True, "\n".join(files))
        if name == "search_code":
            hits = self.workspace.search_code(
                str(args.get("query", "")),
                str(args.get("directory", ".")),
                limit=int(args.get("limit", 50)),
            )
            text = "\n".join(f"{hit['path']}:{hit['line']}: {hit['text']}" for hit in hits)
            if not hits:
                text = "NO_MATCHES"
            return Observation(tool_call.tool_call_id, name, True, text)
        if name == "read_file":
            text = self.workspace.read_text(
                str(args["path"]),
                start_line=int(args.get("start_line", 1)),
                end_line=args.get("end_line"),
            )
            return Observation(tool_call.tool_call_id, name, True, text)
        if name == "write_file":
            path = self.workspace.write_text(
                str(args["path"]),
                str(args.get("content", "")),
                overwrite=bool(args.get("overwrite", False)),
            )
            rel_path = self.workspace.rel(path)
            return Observation(tool_call.tool_call_id, name, True, f"wrote {rel_path}", artifact_paths=[rel_path])
        if name == "apply_patch":
            path = self.workspace.apply_patch(
                str(args["path"]),
                str(args["search"]),
                str(args["replace"]),
            )
            rel_path = self.workspace.rel(path)
            return Observation(tool_call.tool_call_id, name, True, f"patched {rel_path}", artifact_paths=[rel_path])
        if name == "run_tests":
            scope = str(args.get("scope", "all"))
            digest = self.workspace.source_digest()
            result = self.workspace.run_tests(scope, timeout=float(args.get("timeout", 60)))
            passed = result.ok and digest == self.workspace.source_digest()
            self.state.evidence[scope] = TestEvidence(
                scope=scope,
                passed=passed,
                command=result.command,
                exit_code=result.exit_code,
                source_digest=digest,
                output_tail=(result.stdout + "\n" + result.stderr)[-4000:],
                created_at=time.time(),
            )
            return Observation(
                tool_call_id=tool_call.tool_call_id,
                tool=name,
                ok=passed,
                output=result.stdout,
                error=result.stderr if not passed else "",
                source_digest=digest,
                test_scope=scope,
            )
        if name == "run_command":
            result = self.workspace.run_command(
                list(args["command"]),
                timeout=float(args.get("timeout", 30)),
                cwd=str(args.get("cwd", ".")),
            )
            return Observation(
                tool_call_id=tool_call.tool_call_id,
                tool=name,
                ok=result.ok,
                output=result.stdout,
                error=result.stderr,
            )
        raise ValueError(f"unknown tool: {name}")

    def approve(self, token: str, *, approved: bool, actor: str) -> HarnessResult:
        self.decide(token, approved=approved, actor=actor)
        return self._drive()

    def decide(self, token: str, *, approved: bool, actor: str) -> Observation | None:
        """执行人工审批决定，不推进主循环；供 smolagents 宿主在暂停后调用。"""
        state = self.state
        if state is None:
            raise ValueError("no active run")
        if state.status is not TaskStatus.WAITING_APPROVAL or state.pending_tool_call is None:
            raise ValueError("run is not waiting for approval")
        tool_call = state.pending_tool_call
        self.gate.approvals.validate_for(token, tool_call)
        self.gate.approvals.decide(token, approved=approved, actor=actor)
        self.audit.record(
            trace_id=state.trace_id,
            phase=AuditPhase.APPROVAL,
            tool_call_id=tool_call.tool_call_id,
            tool=tool_call.name,
            rule="human_approval",
            decision="approved" if approved else "rejected",
            actor=actor,
            reason="human decision",
            args_digest=tool_call.args_digest(),
        )
        step = state.steps[-1]
        state.pending_tool_call = None
        state.pending_approval_token = None
        transition(state, TaskStatus.RUNNING)
        if not approved:
            observation = Observation(
                tool_call_id=tool_call.tool_call_id,
                tool=tool_call.name,
                ok=False,
                error="rejected by human",
                blocked="human_rejection",
            )
            step.observation = observation
            step.status = StepStatus.REJECTED
            state.observations.append(observation)
            self.checkpoints.save(state)
            return observation
        self._execute_and_record(tool_call, step)
        return step.observation

    def resume(self, checkpoint: RunState, *, approved: bool, actor: str) -> HarnessResult:
        """从 Checkpoint 恢复现场，并处理待审批调用。"""
        self.workspace.restore_baseline(checkpoint.baseline)
        self.state = checkpoint
        if checkpoint.pending_approval_token is None:
            return self._drive()
        return self.approve(checkpoint.pending_approval_token, approved=approved, actor=actor)

    def request_tool(self, name: str, arguments: dict[str, Any], *, tool_call_id: str | None = None) -> Observation:
        """smolagents 工具入口：与主循环共用 Gate、审批、审计与预算。"""
        if self.state is None:
            raise ValueError("start a run before calling tools")
        if self.state.step_index >= self.max_steps:
            raise RuntimeError("step budget exhausted")
        if self.state.tool_call_count >= self.max_tool_calls:
            raise RuntimeError("tool call budget exhausted")
        result = self._handle_tool(ToolCall(tool_call_id or uuid.uuid4().hex[:8], name, arguments))
        if result is not None and result.approval is not None:
            raise ApprovalRequired(result.approval.token, self.state.pending_tool_call)
        return self.state.steps[-1].observation

    def _stop(self, reason: StopReason, message: str, completion: CompletionResult | None = None) -> HarnessResult:
        state = self.state
        transition(state, TaskStatus.FAILED)
        state.stop_reason = reason
        self.audit.record(
            trace_id=state.trace_id,
            phase=AuditPhase.STOP,
            tool_call_id="",
            tool="harness",
            rule="stop",
            decision=reason.value,
            actor="system",
            reason=message,
        )
        self.checkpoints.save(state)
        return HarnessResult(state, reason, completion=completion)
