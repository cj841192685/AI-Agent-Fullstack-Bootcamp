"""Gate：放行、拒绝、人工审批与审批记录。"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from .models import Decision, DecisionAction, ToolCall
from .workspace import SandboxViolation, Workspace

READ_TOOLS = {"list_files", "search_code", "read_file"}
WRITE_TOOLS = {"write_file", "apply_patch"}
TOOL_NAMES = READ_TOOLS | WRITE_TOOLS | {"run_tests", "run_command"}


@dataclass
class ApprovalRecord:
    token: str
    tool_call_id: str
    tool: str
    args_digest: str
    created_at: float
    expires_at: float
    used: bool = False
    actor: str = ""
    approved: bool | None = None


class ApprovalStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._records: dict[str, ApprovalRecord] = {}
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._records = {key: ApprovalRecord(**value) for key, value in data.items()}

    def _persist(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({key: asdict(value) for key, value in self._records.items()}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def issue(self, tool_call: ToolCall, *, ttl_seconds: float = 300.0) -> ApprovalRecord:
        now = time.time()
        record = ApprovalRecord(
            token=uuid.uuid4().hex,
            tool_call_id=tool_call.tool_call_id,
            tool=tool_call.name,
            args_digest=tool_call.args_digest(),
            created_at=now,
            expires_at=now + ttl_seconds,
        )
        self._records[record.token] = record
        self._persist()
        return record

    def decide(self, token: str, *, approved: bool, actor: str) -> ApprovalRecord:
        record = self._records.get(token)
        if record is None:
            raise KeyError("unknown approval token")
        if record.used:
            raise ValueError("approval token already used")
        if time.time() > record.expires_at:
            raise ValueError("approval token expired")
        record.actor = actor
        record.approved = approved
        record.used = True
        self._persist()
        return record

    def validate_for(self, token: str, tool_call: ToolCall) -> ApprovalRecord:
        record = self._records.get(token)
        if record is None:
            raise KeyError("unknown approval token")
        if record.tool_call_id != tool_call.tool_call_id:
            raise ValueError("approval token is bound to a different tool call")
        if record.args_digest != tool_call.args_digest():
            raise ValueError("approval token is bound to different arguments")
        if time.time() > record.expires_at:
            raise ValueError("approval token expired")
        return record


class Gate:
    def __init__(
        self,
        workspace: Workspace,
        *,
        protected_paths: tuple[str, ...] = (".env", "secrets"),
        approvals: ApprovalStore | None = None,
        source_suffixes: tuple[str, ...] = (".py", ".ts", ".js", ".tsx", ".jsx", ".md", ".json", ".yaml", ".yml", ".toml"),
    ):
        self.workspace = workspace
        self.protected_paths = tuple(protected_paths)
        self.approvals = approvals or ApprovalStore(workspace.root / ".harness" / "approvals.json")
        self.source_suffixes = source_suffixes

    def _is_protected(self, rel_path: str) -> bool:
        return any(rel_path == p or rel_path.startswith(p + "/") or rel_path.endswith("/" + p) for p in self.protected_paths)

    def evaluate(self, tool_call: ToolCall) -> Decision:
        name = tool_call.name
        args = tool_call.arguments
        digest = tool_call.args_digest()

        def decide(action: DecisionAction, rule: str, reason: str) -> Decision:
            return Decision(action, rule, reason, tool_call.tool_call_id, "system", digest)

        if name not in TOOL_NAMES:
            return decide(DecisionAction.DENY, "unknown_tool", f"tool {name} is not allowed")

        if name in READ_TOOLS:
            path = str(args.get("path", args.get("directory", ".")))
            try:
                self.workspace.resolve(path)
            except SandboxViolation as exc:
                return decide(DecisionAction.DENY, "path_escape", str(exc))
            return decide(DecisionAction.ALLOW, "read_only", "read-only operation inside workspace")

        if name in WRITE_TOOLS:
            path = str(args.get("path", ""))
            try:
                target = self.workspace.resolve(path)
            except SandboxViolation as exc:
                return decide(DecisionAction.DENY, "path_escape", str(exc))
            rel_path = self.workspace.rel(target)
            if self._is_protected(rel_path):
                return decide(DecisionAction.DENY, "protected_path", f"{rel_path} is protected")
            if self.workspace.is_output(rel_path):
                return decide(DecisionAction.ALLOW, "artifact_write", "artifact write inside permitted directory")
            if target.suffix in self.source_suffixes or target.suffix == "":
                return decide(DecisionAction.REQUIRE_APPROVAL, "source_write", "source modification requires approval")
            return decide(DecisionAction.REQUIRE_APPROVAL, "write_approval", "write operation requires approval")

        if name == "run_tests":
            return decide(DecisionAction.ALLOW, "run_tests", "test execution is allowed")

        return decide(DecisionAction.REQUIRE_APPROVAL, "command_approval", "command execution requires approval")

    def request_approval(self, tool_call: ToolCall, *, ttl_seconds: float = 300.0) -> ApprovalRecord:
        return self.approvals.issue(tool_call, ttl_seconds=ttl_seconds)
