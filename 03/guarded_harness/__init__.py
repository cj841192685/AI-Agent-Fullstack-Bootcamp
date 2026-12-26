"""Guarded Coding Harness：smolagents ToolCallingAgent 主循环上的门禁、沙箱、状态、审批与完成契约。"""

from .audit import AuditLog
from .completion import CompletionContract, CompletionResult
from .gate import ApprovalRecord, ApprovalStore, Gate
from .harness import ApprovalRequired, GuardedHarness, HarnessResult, RunStopped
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
from .smolagents_adapter import GuardedTool, GuardedToolCallingAgent, build_guarded_agent, build_guarded_tools
from .state import CheckpointStore, InvalidTransition, transition
from .testing import FakeModel, tool_call_message
from .workspace import CommandResult, SandboxViolation, Workspace, is_sensitive_path

__all__ = [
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
    "FakeModel",
    "Gate",
    "GuardedHarness",
    "GuardedTool",
    "GuardedToolCallingAgent",
    "HarnessResult",
    "InvalidTransition",
    "Observation",
    "RunState",
    "RunStopped",
    "SandboxViolation",
    "StepRecord",
    "StepStatus",
    "StopReason",
    "TaskStatus",
    "TestEvidence",
    "ToolCall",
    "Workspace",
    "WriteIntent",
    "build_guarded_agent",
    "build_guarded_tools",
    "is_sensitive_path",
    "tool_call_message",
    "transition",
]
