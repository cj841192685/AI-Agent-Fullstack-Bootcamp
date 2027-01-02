"""Gate：执行前 schema 校验、敏感路径与命令策略、重复动作检查与一次性审批。"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .models import Decision, DecisionAction, ToolCall, task_digest
from .state import atomic_write_json
from .workspace import ALLOWED_TEST_SCOPES, SandboxViolation, Workspace


def _object_schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    "list_files": _object_schema(
        {
            "directory": {"type": "string", "minLength": 1},
            "limit": {"type": "integer", "minimum": 1, "maximum": 1000},
        },
        [],
    ),
    "search_code": _object_schema(
        {
            "query": {"type": "string", "minLength": 1},
            "directory": {"type": "string", "minLength": 1},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500},
        },
        ["query"],
    ),
    "read_file": _object_schema(
        {
            "path": {"type": "string", "minLength": 1},
            "start_line": {"type": "integer", "minimum": 1},
            "end_line": {"type": "integer", "minimum": 1},
        },
        ["path"],
    ),
    "write_file": _object_schema(
        {
            "path": {"type": "string", "minLength": 1},
            "content": {"type": "string"},
            "overwrite": {"type": "boolean"},
        },
        ["path", "content"],
    ),
    "apply_patch": _object_schema(
        {
            "path": {"type": "string", "minLength": 1},
            "search": {"type": "string", "minLength": 1},
            "replace": {"type": "string"},
        },
        ["path", "search", "replace"],
    ),
    "run_tests": _object_schema(
        {
            "scope": {"type": "string", "enum": list(ALLOWED_TEST_SCOPES)},
            "timeout": {"type": "number", "minimum": 1, "maximum": 120},
        },
        [],
    ),
    "run_command": _object_schema(
        {
            "command": {
                "type": "array",
                "minItems": 2,
                "items": {"type": "string"},
            },
            "timeout": {"type": "number", "minimum": 1, "maximum": 120},
            "cwd": {"type": "string", "minLength": 1},
        },
        ["command"],
    ),
    "final_answer": _object_schema(
        {"answer": {"type": "string", "minLength": 1}},
        ["answer"],
    ),
}

READ_TOOLS = {"list_files", "search_code", "read_file"}
WRITE_TOOLS = {"write_file", "apply_patch"}
WRITE_INTENT_TOOLS = {"write_file", "apply_patch", "run_tests", "run_command"}
TOOL_NAMES = set(TOOL_SCHEMAS)


def _check_type(expected: str, value: Any) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return True


def validate_schema(schema: dict[str, Any], value: Any, label: str = "arguments") -> tuple[str, str] | None:
    """返回 (rule, reason)；只实现本模块 schema 用到的 JSON Schema 子集。"""
    expected = schema["type"]
    if not _check_type(expected, value):
        return "schema_type", f"{label} must be {expected}, got {type(value).__name__}"
    if "enum" in schema and value not in schema["enum"]:
        return "schema_enum", f"{label} must be one of {schema['enum']}, got {value!r}"

    if expected == "object":
        for key in schema.get("required", []):
            if key not in value:
                return "schema_required", f"missing required argument: {key}"
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in properties:
                    return "schema_additional_properties", f"additional argument not allowed: {key}"
        for key, item in value.items():
            if key in properties:
                error = validate_schema(properties[key], item, key)
                if error is not None:
                    return error

    if expected == "string":
        if "minLength" in schema and len(value) < schema["minLength"]:
            return "schema_range", f"{label} shorter than minLength {schema['minLength']}"
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            return "schema_range", f"{label} longer than maxLength {schema['maxLength']}"
    if expected in {"integer", "number"}:
        if "minimum" in schema and value < schema["minimum"]:
            return "schema_range", f"{label} below minimum {schema['minimum']}"
        if "maximum" in schema and value > schema["maximum"]:
            return "schema_range", f"{label} above maximum {schema['maximum']}"
    if expected == "array":
        if "minItems" in schema and len(value) < schema["minItems"]:
            return "schema_range", f"{label} has fewer than {schema['minItems']} items"
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            return "schema_range", f"{label} has more than {schema['maxItems']} items"
        if "items" in schema:
            for index, item in enumerate(value):
                error = validate_schema(schema["items"], item, f"{label}[{index}]")
                if error is not None:
                    return error
    return None


@dataclass
class ApprovalRecord:
    token: str
    task_digest: str
    tool_call_id: str
    tool: str
    args_digest: str
    created_at: float
    expires_at: float
    used: bool = False
    actor: str = ""
    approved: bool | None = None
    decided_at: float | None = None
    consumed_at: float | None = None
    run_id: str = ""


class ApprovalStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._records: dict[str, ApprovalRecord] = {}
        self._load()

    def _load(self) -> None:
        self._records = {}
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._records = {key: ApprovalRecord(**value) for key, value in data.items()}

    def _persist(self) -> None:
        atomic_write_json(self.path, {key: asdict(value) for key, value in self._records.items()})

    def get(self, token: str) -> ApprovalRecord | None:
        with self._lock:
            self._load()
            return self._records.get(token)

    def issue(
        self,
        tool_call: ToolCall,
        *,
        run_id: str,
        task: str = "",
        ttl_seconds: float = 300.0,
    ) -> ApprovalRecord:
        with self._lock:
            self._load()
            now = time.time()
            record = ApprovalRecord(
                token=uuid.uuid4().hex,
                task_digest=task_digest(task),
                tool_call_id=tool_call.tool_call_id,
                tool=tool_call.name,
                args_digest=tool_call.args_digest(),
                created_at=now,
                expires_at=now + ttl_seconds,
                run_id=run_id,
            )
            self._records[record.token] = record
            self._persist()
            return record

    def validate_for(
        self,
        token: str,
        tool_call: ToolCall,
        *,
        run_id: str | None = None,
        task: str | None = None,
    ) -> ApprovalRecord:
        with self._lock:
            self._load()
            return self._validate_locked(token, tool_call, run_id=run_id, task=task)

    def _validate_locked(
        self,
        token: str,
        tool_call: ToolCall,
        *,
        run_id: str | None,
        task: str | None,
    ) -> ApprovalRecord:
        record = self._records.get(token)
        if record is None:
            raise KeyError("unknown approval token")
        if record.used:
            raise ValueError("approval token already used")
        if time.time() > record.expires_at:
            raise ValueError("approval token expired")
        if run_id is not None and record.run_id != run_id:
            raise ValueError("approval token is bound to a different run")
        if record.tool_call_id != tool_call.tool_call_id:
            raise ValueError("approval token is bound to a different tool call")
        if record.tool != tool_call.name:
            raise ValueError("approval token is bound to a different tool")
        if record.args_digest != tool_call.args_digest():
            raise ValueError("approval token is bound to different arguments")
        if task is not None and record.task_digest != task_digest(task):
            raise ValueError("approval token is bound to a different task")
        return record

    def decide(self, token: str, *, approved: bool, actor: str) -> ApprovalRecord:
        with self._lock:
            self._load()
            record = self._records.get(token)
            if record is None:
                raise KeyError("unknown approval token")
            if record.used or record.approved is not None:
                raise ValueError("approval token already decided or used")
            if time.time() > record.expires_at:
                raise ValueError("approval token expired")
            record.actor = actor
            record.approved = approved
            record.decided_at = time.time()
            self._persist()
            return record

    def consume(
        self,
        token: str,
        tool_call: ToolCall,
        *,
        run_id: str,
        task: str | None = None,
    ) -> ApprovalRecord:
        """执行前原子消费一次已批准凭证；运行编号、任务、工具、调用编号与参数均需匹配。"""
        with self._lock:
            self._load()
            record = self._validate_locked(token, tool_call, run_id=run_id, task=task)
            if record.approved is not True:
                raise ValueError("approval was not granted")
            record.used = True
            record.consumed_at = time.time()
            self._persist()
            return record


class Gate:
    def __init__(
        self,
        workspace: Workspace,
        *,
        protected_paths: tuple[str, ...] = (),
        approvals: ApprovalStore | None = None,
        source_suffixes: tuple[str, ...] = (".py", ".ts", ".js", ".tsx", ".jsx", ".md", ".json", ".yaml", ".yml", ".toml"),
        repeat_threshold: int = 3,
    ):
        self.workspace = workspace
        self.protected_paths = tuple(protected_paths)
        self.approvals = approvals or ApprovalStore(workspace.root / ".harness" / "approvals.json")
        self.source_suffixes = source_suffixes
        self.repeat_threshold = repeat_threshold

    def _is_extra_protected(self, rel_path: str) -> bool:
        return any(
            rel_path == p or rel_path.startswith(p + "/") or rel_path.endswith("/" + p)
            for p in self.protected_paths
        )

    def _check_repeat(self, tool_call: ToolCall, history: list[ToolCall]) -> Decision | None:
        signature = tool_call.signature()
        streak = 1
        for item in reversed(history):
            if item.signature() != signature:
                break
            streak += 1
        if streak >= self.repeat_threshold:
            return Decision(
                DecisionAction.DENY,
                "repeated_action",
                f"identical tool call repeated {streak} consecutive times",
                tool_call.tool_call_id,
                "system",
                tool_call.args_digest(),
            )
        return None

    def _validate_approval_token(
        self,
        token: str,
        tool_call: ToolCall,
        task: str,
        run_id: str | None,
    ) -> str | None:
        try:
            record = self.approvals.validate_for(token, tool_call, run_id=run_id, task=task)
        except (KeyError, ValueError) as exc:
            return str(exc)
        if record.approved is not True:
            return "approval has not been granted"
        return None

    def evaluate(
        self,
        tool_call: ToolCall,
        *,
        task: str = "",
        approval_token: str | None = None,
        history: list[ToolCall] | None = None,
        run_id: str | None = None,
    ) -> Decision:
        name = tool_call.name
        args = tool_call.arguments
        digest = tool_call.args_digest()
        sandbox_checked = False
        sandbox_rule = ""

        def decide(action: DecisionAction, rule: str, reason: str) -> Decision:
            return Decision(
                action,
                rule,
                reason,
                tool_call.tool_call_id,
                "system",
                digest,
                sandbox_checked=sandbox_checked,
                sandbox_rule=sandbox_rule,
            )

        schema = TOOL_SCHEMAS.get(name)
        if schema is None:
            return decide(DecisionAction.DENY, "unknown_tool", f"tool {name} is not allowed")

        error = validate_schema(schema, args)
        if error is not None:
            return decide(DecisionAction.DENY, error[0], error[1])
        if name == "final_answer" and not args["answer"].strip():
            return decide(DecisionAction.DENY, "schema_invalid", "final answer must not be blank")

        try:
            if name in {"read_file", "write_file", "apply_patch"}:
                target = self.workspace.resolve(args["path"])
                if self._is_extra_protected(self.workspace.rel(target)):
                    sandbox_checked = True
                    sandbox_rule = "protected_path"
                    return decide(DecisionAction.DENY, "protected_path", "path is protected")
                sandbox_checked = True
                sandbox_rule = "path_boundary"
            elif name in {"list_files", "search_code"}:
                directory = args.get("directory", ".")
                self.workspace.resolve(directory, must_exist=True)
                sandbox_checked = True
                sandbox_rule = "path_boundary"
            elif name == "run_command":
                self.workspace.validate_command(args["command"], cwd=args.get("cwd", "."))
                sandbox_checked = True
                sandbox_rule = "command_policy"
        except SandboxViolation as exc:
            sandbox_checked = True
            sandbox_rule = exc.rule
            return decide(DecisionAction.DENY, exc.rule, str(exc))
        except (FileNotFoundError, NotADirectoryError) as exc:
            return decide(DecisionAction.DENY, "path_missing", str(exc))

        repeat = self._check_repeat(tool_call, list(history or []))
        if repeat is not None:
            return repeat

        if name in READ_TOOLS or name == "final_answer" or name == "run_tests":
            return decide(DecisionAction.ALLOW, "read_only" if name in READ_TOOLS else name, f"{name} allowed by policy")

        if name in WRITE_TOOLS:
            if approval_token is not None:
                token_error = self._validate_approval_token(approval_token, tool_call, task, run_id)
                if token_error is not None:
                    return decide(DecisionAction.DENY, "approval_invalid", token_error)
                return decide(DecisionAction.ALLOW, "approval_validated", "human approval validated for this call")
            return decide(
                DecisionAction.REQUIRE_APPROVAL,
                "write_approval",
                "all write operations (source and artifacts) require approval",
            )

        if approval_token is not None:
            token_error = self._validate_approval_token(approval_token, tool_call, task, run_id)
            if token_error is not None:
                return decide(DecisionAction.DENY, "approval_invalid", token_error)
            return decide(DecisionAction.ALLOW, "approval_validated", "human approval validated for this call")
        return decide(DecisionAction.REQUIRE_APPROVAL, "command_approval", "command execution requires approval")

    def request_approval(
        self,
        tool_call: ToolCall,
        *,
        run_id: str,
        task: str = "",
        ttl_seconds: float = 300.0,
    ) -> ApprovalRecord:
        return self.approvals.issue(tool_call, run_id=run_id, task=task, ttl_seconds=ttl_seconds)
