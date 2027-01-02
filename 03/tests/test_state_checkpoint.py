import hashlib
import json

import pytest

from guarded_harness.models import RunState, TaskStatus, ToolCall, WriteIntent
from guarded_harness.state import CheckpointStore, InvalidTransition, transition
from guarded_harness.workspace import Workspace


def make_state():
    return RunState(
        trace_id="t-1",
        task="fix bug",
        status=TaskStatus.RUNNING,
        plan=["定位缺陷", "修复并审批", "验证"],
        max_steps=9,
        max_tool_calls=21,
        max_time_seconds=120.0,
        max_tokens=5000,
        step_index=3,
        tool_call_count=4,
        elapsed_seconds=12.5,
        tokens_input=300,
        tokens_output=120,
        baseline={"src/app.py": "value = 1\n"},
        pending_tool_call=ToolCall("c1", "apply_patch", {"path": "src/app.py", "search": "1", "replace": "2"}),
        pending_approval_token="approval-1",
        model_history=[{"step_number": 1, "model_output": None, "tool_calls": [], "observations": "ok"}],
    )


def test_checkpoint_roundtrip_preserves_plan_budget_history_and_pending(tmp_path):
    store = CheckpointStore(tmp_path / "checkpoints")
    state = make_state()
    state.pending_write = WriteIntent("c1", "apply_patch", "abc", "def", 123.0)
    store.save(state)
    loaded = store.load("t-1")

    assert loaded.task == "fix bug" and loaded.status is TaskStatus.RUNNING
    assert loaded.plan == ["定位缺陷", "修复并审批", "验证"]
    assert loaded.max_steps == 9 and loaded.max_tool_calls == 21
    assert loaded.max_time_seconds == 120.0 and loaded.max_tokens == 5000
    assert loaded.step_index == 3 and loaded.tool_call_count == 4 and loaded.elapsed_seconds == 12.5
    assert loaded.tokens_input == 300 and loaded.tokens_output == 120
    assert loaded.pending_tool_call.tool_call_id == "c1"
    assert loaded.pending_approval_token == "approval-1"
    assert loaded.pending_write is not None and loaded.pending_write.tool_call_id == "c1"
    assert loaded.model_history == state.model_history


def test_checkpoint_checksum_detects_tampering(tmp_path):
    store = CheckpointStore(tmp_path / "checkpoints")
    path = store.save(make_state())
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["state"]["max_steps"] = 999
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        store.load("t-1")


def test_state_machine_transitions():
    state = make_state()
    transition(state, TaskStatus.WAITING_APPROVAL)
    transition(state, TaskStatus.RUNNING)
    transition(state, TaskStatus.COMPLETED)
    assert state.status is TaskStatus.COMPLETED
    with pytest.raises(InvalidTransition):
        transition(state, TaskStatus.RUNNING)


def test_checkpoint_file_is_atomic_and_reloadable(tmp_path):
    store = CheckpointStore(tmp_path / "checkpoints")
    state = make_state()
    store.save(state)
    state.task = "fix bug and verify"
    store.save(state)
    assert store.load("t-1").task == "fix bug and verify"
    assert not list((tmp_path / "checkpoints").glob(".tmp-*"))


def test_restore_baseline_keeps_diff_after_restart(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("value = 1\n", encoding="utf-8")
    store = CheckpointStore(tmp_path / "checkpoints")

    workspace = Workspace(root)
    state = make_state()
    state.baseline = workspace.snapshot_baseline()
    state.last_workspace_digest = workspace.workspace_digest()
    store.save(state)
    loaded = store.load("t-1")

    workspace.write_text("src/app.py", "value = 2\n", overwrite=True)
    fresh = Workspace(root)
    assert fresh.diff() == ""

    fresh.restore_baseline(loaded.baseline)
    assert "-value = 1" in fresh.diff()


def test_independent_process_readonly_resume_budget_and_history_continuity(tmp_path, worker):
    root = tmp_path / "xproc_readonly"
    phase1, _ = worker(
        [
            "pause-approval",
            "--root",
            str(root),
            "--trace",
            "ro-trace",
            "--init",
            "--max-steps",
            "8",
            "--max-tool-calls",
            "20",
        ]
    )
    assert phase1["status"] == "waiting_approval"
    assert phase1["step_index"] == 5 and phase1["tool_call_count"] == 5

    # 人工拒绝补丁，后续只做只读调用；验证剩余轮数从 3 继续而不是重置为 8
    worker(["decide", "--root", str(root), "--trace", "ro-trace", "--approve", "false", "--actor", "bob"])
    resumed, _ = worker(["resume-readonly", "--root", str(root), "--trace", "ro-trace"])

    assert resumed["load_blocked"] is False
    assert resumed["model_calls_made"] == 3, "max_steps=8, used=5 before resume -> exactly 3 more model turns allowed"
    assert resumed["step_index"] == 8
    assert resumed["budget"]["limits"] == phase1["budget"]["limits"]
    assert resumed["budget"]["limits"]["max_steps"] == 8
    assert resumed["stop_reason"] == "max_steps"
    assert resumed["status"] == "failed"
    assert resumed["prior_read_observation_seen"] is True, "resumed model received phase-1 read tool output"
    assert resumed["diff"] == "", "rejected write and read-only continuation left source unchanged"
    assert resumed["worker_pid"] != phase1["worker_pid"]


def test_independent_process_write_intent_crash_is_never_replayed(tmp_path, worker):
    root = tmp_path / "xproc_crash"
    _, crash_rc = worker(
        ["crash-write", "--root", str(root), "--trace", "crash-t", "--init"],
        expect_returncode=23,
    )
    assert crash_rc == 23

    target = root / "src" / "session.py"
    hash_after_crash = hashlib.sha256(target.read_bytes()).hexdigest()

    resumed, _ = worker(["resume-only", "--root", str(root), "--trace", "crash-t"])
    assert resumed["status_after_load"] == "failed"
    assert resumed["stop_reason"] == "write_intent_pending"
    assert resumed["status"] == "failed"
    assert resumed["model_calls_made"] == 0, "neither load nor public run invoked model to replay write"
    assert resumed["pending_write_still_recorded"] is True
    assert resumed["pending_write_tool_call_id"] == "crash-write-call-1"
    assert resumed["intent_audit_count"] == 1
    assert resumed["execute_audit_count_for_crash_call"] == 0
    assert resumed["content_hash_unchanged"] and resumed["mtime_unchanged"]
    assert hashlib.sha256(target.read_bytes()).hexdigest() == hash_after_crash
    assert resumed["audit_chain_valid"] is True


def test_independent_process_external_workspace_change_stops(tmp_path, worker):
    root = tmp_path / "xproc_ext"
    paused, _ = worker(["pause-approval", "--root", str(root), "--trace", "ext-t", "--init"])
    assert paused["status"] == "waiting_approval"

    target = root / "src" / "session.py"
    target.write_text(target.read_text(encoding="utf-8") + "\nexternal_change = True\n", encoding="utf-8")

    resumed, _ = worker(["resume-only", "--root", str(root), "--trace", "ext-t"])
    assert resumed["status"] == "failed"
    assert resumed["stop_reason"] == "workspace_changed"
    assert resumed["model_calls_made"] == 0


def test_independent_process_approved_write_runs_once_and_completes(tmp_path, worker):
    root = tmp_path / "xproc_ok"
    p1, _ = worker(["pause-approval", "--root", str(root), "--trace", "ok-t", "--init"])
    d1, _ = worker(["decide", "--root", str(root), "--trace", "ok-t", "--approve", "true", "--actor", "alice"])
    p2, _ = worker(["resume-run", "--root", str(root), "--trace", "ok-t"])

    assert p2["status"] == "waiting_approval" and p2["pending_tool_call_id"] == "w_report"
    assert p2["report_exists"] is False, "artifact report must not touch disk before its approval"
    assert not (root / "artifacts" / "report.md").exists()

    d2, _ = worker(["decide", "--root", str(root), "--trace", "ok-t", "--approve", "true", "--actor", "bob"])
    p3, _ = worker(["resume-run", "--root", str(root), "--trace", "ok-t"])

    pids = {p1["worker_pid"], d1["worker_pid"], p2["worker_pid"], d2["worker_pid"], p3["worker_pid"]}
    assert len(pids) == 5, "five distinct OS processes must participate"
    assert {p1["run_id"], d1["run_id"], p2["run_id"], d2["run_id"], p3["run_id"]} == {"ok-t"}
    assert d1["run_id"] == d2["run_id"] == "ok-t"
    assert p3["status"] == "completed" and p3["stop_reason"] == "completed"
    assert p3["report_exists"] is True
    assert p3["budget"]["limits"] == p1["budget"]["limits"]
    assert p3["step_index"] > p1["step_index"]
    assert p3["history_restored_prior_tool_id"] and p3["history_restored_prefail_observation"]

    from guarded_harness.audit import AuditLog

    audit = AuditLog(root / ".harness" / "audit.jsonl")
    entries = audit.read("ok-t")
    patch_exec = [e for e in entries if e["phase"] == "execute" and e["tool_call_id"] == "w_patch"]
    report_exec = [e for e in entries if e["phase"] == "execute" and e["tool_call_id"] == "w_report"]
    assert len(patch_exec) == 1 and patch_exec[0]["tool"] == "apply_patch"
    assert len(report_exec) == 1 and report_exec[0]["tool"] == "write_file"
    consumed = [e for e in entries if e["phase"] == "approval" and e["rule"] == "approval_consumed"]
    assert len(consumed) == 2 and all(e["run_id"] == "ok-t" for e in consumed)
    assert audit.verify_chain()
