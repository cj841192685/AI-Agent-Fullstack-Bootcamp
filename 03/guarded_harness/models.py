"""Guarded harness 的数据类型与状态枚举。"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class DecisionAction(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


class TaskStatus(str, Enum):
    CREATED = "created"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"


class StopReason(str, Enum):
    COMPLETED = "completed"
    MAX_STEPS = "max_steps"
    MAX_TOOL_CALLS = "max_tool_calls"
    COMPLETION_REJECTED = "completion_rejected"
    ERROR = "error"


class ActionKind(str, Enum):
    TOOL = "tool"
    FINAL = "final"


class AuditPhase(str, Enum):
    START = "start"
    GATE = "gate"
    APPROVAL = "approval"
    EXECUTE = "execute"
    COMPLETE = "complete"
    STOP = "stop"


class StepStatus(str, Enum):
    PENDING = "pending"
    DENIED = "denied"
    WAITING_APPROVAL = "waiting_approval"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REJECTED = "rejected"
    COMPLETED = "completed"


@dataclass
class ToolCall:
    tool_call_id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)

    def args_digest(self) -> str:
        payload = json.dumps(self.arguments, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ToolCall":
        return cls(
            tool_call_id=str(data["tool_call_id"]),
            name=str(data["name"]),
            arguments=dict(data.get("arguments") or {}),
        )


@dataclass
class AgentAction:
    kind: ActionKind
    tool_call: ToolCall | None = None
    final_answer: str | None = None

    @classmethod
    def tool(cls, tool_call_id: str, name: str, **arguments: Any) -> "AgentAction":
        return cls(ActionKind.TOOL, ToolCall(tool_call_id, name, arguments))

    @classmethod
    def final(cls, answer: str) -> "AgentAction":
        return cls(ActionKind.FINAL, final_answer=answer)


@dataclass
class Decision:
    action: DecisionAction
    rule: str
    reason: str = ""
    tool_call_id: str = ""
    actor: str = "system"
    args_digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["action"] = self.action.value
        return data


@dataclass
class Observation:
    tool_call_id: str
    tool: str
    ok: bool
    output: str = ""
    error: str = ""
    blocked: str | None = None
    artifact_paths: list[str] = field(default_factory=list)
    source_digest: str | None = None
    test_scope: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class StepRecord:
    index: int
    tool_call: ToolCall | None
    decision: Decision | None
    observation: Observation | None
    status: StepStatus = StepStatus.PENDING
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "tool_call": self.tool_call.to_dict() if self.tool_call else None,
            "decision": self.decision.to_dict() if self.decision else None,
            "observation": self.observation.to_dict() if self.observation else None,
            "status": self.status.value,
            "note": self.note,
        }


@dataclass
class TestEvidence:
    __test__ = False

    scope: str
    passed: bool
    command: list[str]
    exit_code: int
    source_digest: str
    output_tail: str = ""
    created_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RunState:
    trace_id: str
    task: str
    status: TaskStatus = TaskStatus.CREATED
    stop_reason: StopReason | None = None
    step_index: int = 0
    tool_call_count: int = 0
    steps: list[StepRecord] = field(default_factory=list)
    observations: list[Observation] = field(default_factory=list)
    evidence: dict[str, TestEvidence] = field(default_factory=dict)
    baseline: dict[str, str] = field(default_factory=dict)
    pending_tool_call: ToolCall | None = None
    pending_approval_token: str | None = None
    final_answer: str | None = None
    completion_missing: list[str] = field(default_factory=list)
    created_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "task": self.task,
            "status": self.status.value,
            "stop_reason": self.stop_reason.value if self.stop_reason else None,
            "step_index": self.step_index,
            "tool_call_count": self.tool_call_count,
            "steps": [step.to_dict() for step in self.steps],
            "observations": [observation.to_dict() for observation in self.observations],
            "evidence": {scope: evidence.to_dict() for scope, evidence in self.evidence.items()},
            "baseline": dict(self.baseline),
            "pending_tool_call": self.pending_tool_call.to_dict() if self.pending_tool_call else None,
            "pending_approval_token": self.pending_approval_token,
            "final_answer": self.final_answer,
            "completion_missing": list(self.completion_missing),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RunState":
        state = cls(trace_id=str(data["trace_id"]), task=str(data.get("task", "")))
        state.status = TaskStatus(data.get("status", TaskStatus.CREATED.value))
        stop_reason = data.get("stop_reason")
        state.stop_reason = StopReason(stop_reason) if stop_reason else None
        state.step_index = int(data.get("step_index", 0))
        state.tool_call_count = int(data.get("tool_call_count", 0))
        state.steps = [
            StepRecord(
                index=int(step["index"]),
                tool_call=ToolCall.from_dict(step["tool_call"]) if step.get("tool_call") else None,
                decision=Decision(
                    action=DecisionAction(step["decision"]["action"]),
                    rule=step["decision"].get("rule", ""),
                    reason=step["decision"].get("reason", ""),
                    tool_call_id=step["decision"].get("tool_call_id", ""),
                    actor=step["decision"].get("actor", "system"),
                    args_digest=step["decision"].get("args_digest", ""),
                )
                if step.get("decision")
                else None,
                observation=Observation(**step["observation"]) if step.get("observation") else None,
                status=StepStatus(step.get("status", StepStatus.PENDING.value)),
                note=step.get("note", ""),
            )
            for step in data.get("steps") or []
        ]
        state.observations = [Observation(**item) for item in data.get("observations") or []]
        state.evidence = {
            scope: TestEvidence(**item) for scope, item in (data.get("evidence") or {}).items()
        }
        state.baseline = {str(key): str(value) for key, value in (data.get("baseline") or {}).items()}
        if data.get("pending_tool_call"):
            state.pending_tool_call = ToolCall.from_dict(data["pending_tool_call"])
        state.pending_approval_token = data.get("pending_approval_token")
        state.final_answer = data.get("final_answer")
        state.completion_missing = list(data.get("completion_missing") or [])
        state.created_at = float(data.get("created_at", 0.0))
        state.updated_at = float(data.get("updated_at", 0.0))
        return state
