"""Guarded Coding Harness：在 smolagents 外层加门禁、沙箱、状态、审计与完成判定。"""

from .audit import AuditLog
from .completion import CompletionContract, CompletionResult
from .gate import ApprovalRecord, ApprovalStore, Gate
from .harness import ApprovalRequired, GuardedHarness, HarnessResult, Proposer, ScriptedProposer
from .models import (
    ActionKind,
    AgentAction,
    AuditPhase,
    Decision,
    DecisionAction,
    Observation,
    RunState,
    StepStatus,
    StopReason,
    TaskStatus,
    TestEvidence,
    ToolCall,
)
from .state import CheckpointStore, InvalidTransition, transition
from .workspace import CommandResult, SandboxViolation, Workspace

__all__ = [
    "ActionKind",
    "AgentAction",
    "ApprovalRecord",
    "ApprovalRequired",
    "ApprovalStore",
    "AuditLog",
    "AuditPhase",
    "CheckpointStore",
    "CommandResult",
    "CompletionContract",
    "CompletionResult",
    "Decision",
    "DecisionAction",
    "Gate",
    "GuardedHarness",
    "HarnessResult",
    "InvalidTransition",
    "Observation",
    "Proposer",
    "RunState",
    "SandboxViolation",
    "ScriptedProposer",
    "StepStatus",
    "StopReason",
    "TaskStatus",
    "TestEvidence",
    "ToolCall",
    "Workspace",
    "transition",
]
