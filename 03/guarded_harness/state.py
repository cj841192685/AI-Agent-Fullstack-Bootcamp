"""Checkpoint 持久化与任务状态迁移。"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from .audit import AuditLog
from .models import AuditPhase, RunState, TaskStatus

ALLOWED_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.CREATED: frozenset({TaskStatus.RUNNING, TaskStatus.FAILED}),
    TaskStatus.RUNNING: frozenset({TaskStatus.WAITING_APPROVAL, TaskStatus.COMPLETED, TaskStatus.FAILED}),
    TaskStatus.WAITING_APPROVAL: frozenset({TaskStatus.RUNNING, TaskStatus.FAILED}),
    TaskStatus.COMPLETED: frozenset(),
    TaskStatus.FAILED: frozenset(),
}


class InvalidTransition(ValueError):
    pass


def transition(
    state: RunState,
    target: TaskStatus,
    audit: AuditLog | None = None,
    tool_call_id: str = "",
) -> RunState:
    if target not in ALLOWED_TRANSITIONS[state.status]:
        raise InvalidTransition(f"cannot transition {state.status.value} -> {target.value}")
    previous = state.status
    state.status = target
    state.updated_at = time.time()
    if audit is not None:
        call_id = tool_call_id or (state.pending_tool_call.tool_call_id if state.pending_tool_call else "")
        audit.record(
            trace_id=state.trace_id,
            phase=AuditPhase.STATE,
            tool_call_id=call_id,
            tool="harness",
            rule="state_transition",
            decision=target.value,
            actor="system",
            reason=f"{previous.value} -> {target.value}",
            extra={"from_status": previous.value, "to_status": target.value},
        )
    return state


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        dir_fd = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


class CheckpointStore:
    def __init__(self, directory: str | Path):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def path_for(self, trace_id: str) -> Path:
        safe = "".join(char if char.isalnum() or char in "-_." else "_" for char in trace_id)
        return self.directory / f"{safe}.json"

    @staticmethod
    def _checksum(payload: dict[str, Any]) -> str:
        body = {key: value for key, value in payload.items() if key != "checksum"}
        encoded = json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def save(self, state: RunState) -> Path:
        state.updated_at = time.time()
        body: dict[str, Any] = {
            "version": 1,
            "saved_at": state.updated_at,
            "state": state.to_dict(),
        }
        body["checksum"] = self._checksum(body)
        target = self.path_for(state.trace_id)
        atomic_write_json(target, body)
        return target

    def load(self, trace_id: str) -> RunState:
        path = self.path_for(trace_id)
        if not path.exists():
            raise FileNotFoundError(f"no checkpoint for {trace_id}")
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("checksum") != self._checksum(payload):
            raise ValueError("checkpoint checksum mismatch")
        if int(payload.get("version", 0)) != 1:
            raise ValueError("unsupported checkpoint version")
        return RunState.from_dict(payload["state"])
