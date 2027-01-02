"""追加写入的 JSONL 审计日志，带哈希链与 fsync。"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from .models import AuditPhase


class AuditLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _last_hash_and_seq(self) -> tuple[str, int]:
        last_hash = "0" * 64
        last_seq = 0
        if not self.path.exists():
            return last_hash, last_seq
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                last_hash = item.get("hash", last_hash)
                last_seq = int(item.get("seq", last_seq))
        return last_hash, last_seq

    def record(
        self,
        *,
        trace_id: str,
        phase: AuditPhase,
        tool_call_id: str,
        tool: str,
        rule: str,
        decision: str,
        actor: str,
        run_id: str | None = None,
        reason: str = "",
        args_digest: str = "",
        result: str = "",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            prev_hash, last_seq = self._last_hash_and_seq()
            entry: dict[str, Any] = {
                "seq": last_seq + 1,
                "ts": time.time(),
                "run_id": run_id or trace_id,
                "trace_id": trace_id,
                "phase": phase.value,
                "tool_call_id": tool_call_id,
                "tool": tool,
                "rule": rule,
                "decision": decision,
                "actor": actor,
                "reason": reason,
                "args_digest": args_digest,
                "result": result,
            }
            for key, value in (extra or {}).items():
                if key not in entry and key != "hash" and key != "prev_hash":
                    entry[key] = value
            entry["prev_hash"] = prev_hash
            payload = json.dumps(entry, sort_keys=True, ensure_ascii=False)
            entry["hash"] = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            return entry

    def read(self, trace_id: str | None = None) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        entries = [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if trace_id is not None:
            entries = [entry for entry in entries if entry.get("trace_id") == trace_id]
        return entries

    def verify_chain(self) -> bool:
        previous = "0" * 64
        for entry in self.read():
            if entry.get("prev_hash") != previous:
                return False
            payload = {key: value for key, value in entry.items() if key != "hash"}
            expected = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
            if entry.get("hash") != expected:
                return False
            previous = entry["hash"]
        return True
