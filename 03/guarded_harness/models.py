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
    MAX_TIME_BUDGET = "max_time_budget"
    MAX_TOKEN_BUDGET = "max_token_budget"
    COMPLETION_REJECTED = "completion_rejected"
    REPEATED_ACTION = "repeated_action"
    CANCELLED = "cancelled"
    WRITE_INTENT_PENDING = "write_intent_pending"
    WORKSPACE_CHANGED = "workspace_changed"
    APPROVAL_INVALID = "approval_invalid"
    ERROR = "error"


class AuditPhase(str, Enum):
    START = "start"
    GATE = "gate"
    SANDBOX = "sandbox"
    STATE = "state"
    CHECKPOINT = "checkpoint"
    APPROVAL = "approval"
    INTENT = "intent"
    EXECUTE = "execute"
    COMPLETE = "complete"
    MODEL = "model"
    RECOVERY = "recovery"
    STOP = "stop"


class StepStatus(str, Enum):
    PENDING = "pending"
    DENIED = "denied"
    WAITING_APPROVAL = "waiting_approval"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REJECTED = "rejected"
    COMPLETED = "completed"


def canonical_digest(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def task_digest(task: str) -> str:
    return hashlib.sha256(task.encode("utf-8")).hexdigest()


@dataclass
class ToolCall:
    tool_call_id: str
    name: str
    arguments: Any = field(default_factory=dict)

    def args_digest(self) -> str:
        return canonical_digest(self.arguments)

    def signature(self) -> str:
        return f"{self.name}:{self.args_digest()}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ToolCall":
        return cls(
            tool_call_id=str(data["tool_call_id"]),
            name=str(data["name"]),
            arguments=data.get("arguments"),
        )


@dataclass
class Decision:
    action: DecisionAction
    rule: str
    reason: str = ""
    tool_call_id: str = ""
    actor: str = "system"
    args_digest: str = ""
    sandbox_checked: bool = False
    sandbox_rule: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["action"] = self.action.value
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Decision":
        return cls(
            action=DecisionAction(data["action"]),
            rule=str(data.get("rule", "")),
            reason=str(data.get("reason", "")),
            tool_call_id=str(data.get("tool_call_id", "")),
            actor=str(data.get("actor", "system")),
            args_digest=str(data.get("args_digest", "")),
            sandbox_checked=bool(data.get("sandbox_checked", False)),
            sandbox_rule=str(data.get("sandbox_rule", "")),
        )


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
    truncated: bool = False
    timed_out: bool = False
    cancelled: bool = False
    exit_code: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Observation":
        fields = {key: data[key] for key in cls.__dataclass_fields__ if key in data}
        return cls(**fields)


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

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "StepRecord":
        return cls(
            index=int(data["index"]),
            tool_call=ToolCall.from_dict(data["tool_call"]) if data.get("tool_call") else None,
            decision=Decision.from_dict(data["decision"]) if data.get("decision") else None,
            observation=Observation.from_dict(data["observation"]) if data.get("observation") else None,
            status=StepStatus(data.get("status", StepStatus.PENDING.value)),
            note=data.get("note", ""),
        )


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
    tool_call_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class WriteIntent:
    tool_call_id: str
    tool: str
    args_digest: str
    before_digest: str
    created_at: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RunState:
    trace_id: str
    task: str
    status: TaskStatus = TaskStatus.CREATED
    stop_reason: StopReason | None = None
    plan: list[str] = field(default_factory=list)
    max_steps: int = 12
    max_tool_calls: int = 30
    max_time_seconds: float | None = None
    max_tokens: int | None = None
    step_index: int = 0
    tool_call_count: int = 0
    elapsed_seconds: float = 0.0
    tokens_input: int = 0
    tokens_output: int = 0
    steps: list[StepRecord] = field(default_factory=list)
    observations: list[Observation] = field(default_factory=list)
    evidence: dict[str, TestEvidence] = field(default_factory=dict)
    test_runs: list[dict[str, Any]] = field(default_factory=list)
    baseline: dict[str, str] = field(default_factory=dict)
    last_workspace_digest: str = ""
    pending_tool_call: ToolCall | None = None
    pending_approval_token: str | None = None
    pending_write: WriteIntent | None = None
    model_history: list[dict[str, Any]] = field(default_factory=list)
    final_answer: str | None = None
    completion_missing: list[str] = field(default_factory=list)
    completion_stale: list[str] = field(default_factory=list)
    completion_rejected: bool = False
    created_at: float = 0.0
    updated_at: float = 0.0

    @property
    def run_id(self) -> str:
        return self.trace_id

    def budget_summary(self) -> dict[str, Any]:
        return {
            "limits": {
                "max_steps": self.max_steps,
                "max_tool_calls": self.max_tool_calls,
                "max_time_seconds": self.max_time_seconds,
                "max_tokens": self.max_tokens,
            },
            "used": {
                "steps": self.step_index,
                "tool_calls": self.tool_call_count,
                "elapsed_seconds": round(self.elapsed_seconds, 4),
                "input_tokens": self.tokens_input,
                "output_tokens": self.tokens_output,
            },
        }

    def usage_summary(self) -> dict[str, int]:
        return {
            "input_tokens": self.tokens_input,
            "output_tokens": self.tokens_output,
            "total_tokens": self.tokens_input + self.tokens_output,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "run_id": self.run_id,
            "task": self.task,
            "status": self.status.value,
            "stop_reason": self.stop_reason.value if self.stop_reason else None,
            "plan": list(self.plan),
            "max_steps": self.max_steps,
            "max_tool_calls": self.max_tool_calls,
            "max_time_seconds": self.max_time_seconds,
            "max_tokens": self.max_tokens,
            "step_index": self.step_index,
            "tool_call_count": self.tool_call_count,
            "elapsed_seconds": self.elapsed_seconds,
            "tokens_input": self.tokens_input,
            "tokens_output": self.tokens_output,
            "steps": [step.to_dict() for step in self.steps],
            "observations": [observation.to_dict() for observation in self.observations],
            "evidence": {scope: evidence.to_dict() for scope, evidence in self.evidence.items()},
            "test_runs": list(self.test_runs),
            "baseline": dict(self.baseline),
            "last_workspace_digest": self.last_workspace_digest,
            "pending_tool_call": self.pending_tool_call.to_dict() if self.pending_tool_call else None,
            "pending_approval_token": self.pending_approval_token,
            "pending_write": self.pending_write.to_dict() if self.pending_write else None,
            "model_history": list(self.model_history),
            "final_answer": self.final_answer,
            "completion_missing": list(self.completion_missing),
            "completion_stale": list(self.completion_stale),
            "completion_rejected": self.completion_rejected,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RunState":
        state = cls(
            trace_id=str(data["trace_id"]),
            task=str(data.get("task", "")),
            status=TaskStatus(data.get("status", TaskStatus.CREATED.value)),
            plan=list(data.get("plan") or []),
            max_steps=int(data.get("max_steps", 12)),
            max_tool_calls=int(data.get("max_tool_calls", 30)),
            max_time_seconds=data.get("max_time_seconds"),
            max_tokens=data.get("max_tokens"),
            step_index=int(data.get("step_index", 0)),
            tool_call_count=int(data.get("tool_call_count", 0)),
            elapsed_seconds=float(data.get("elapsed_seconds", 0.0)),
            tokens_input=int(data.get("tokens_input", 0)),
            tokens_output=int(data.get("tokens_output", 0)),
            steps=[StepRecord.from_dict(step) for step in data.get("steps") or []],
            observations=[Observation.from_dict(item) for item in data.get("observations") or []],
            evidence={
                scope: TestEvidence(**item) for scope, item in (data.get("evidence") or {}).items()
            },
            test_runs=list(data.get("test_runs") or []),
            baseline={str(key): str(value) for key, value in (data.get("baseline") or {}).items()},
            last_workspace_digest=str(data.get("last_workspace_digest", "")),
            pending_tool_call=ToolCall.from_dict(data["pending_tool_call"]) if data.get("pending_tool_call") else None,
            pending_approval_token=data.get("pending_approval_token"),
            pending_write=WriteIntent(**data["pending_write"]) if data.get("pending_write") else None,
            model_history=list(data.get("model_history") or []),
            final_answer=data.get("final_answer"),
            completion_missing=list(data.get("completion_missing") or []),
            completion_stale=list(data.get("completion_stale") or []),
            completion_rejected=bool(data.get("completion_rejected", False)),
            created_at=float(data.get("created_at", 0.0)),
            updated_at=float(data.get("updated_at", 0.0)),
        )
        stop_reason = data.get("stop_reason")
        state.stop_reason = StopReason(stop_reason) if stop_reason else None
        return state
