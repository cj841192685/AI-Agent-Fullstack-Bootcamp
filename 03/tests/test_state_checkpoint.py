import json

import pytest

from guarded_harness.models import RunState, TaskStatus, ToolCall
from guarded_harness.state import CheckpointStore, InvalidTransition, transition
from guarded_harness.workspace import Workspace


def make_state():
    return RunState(
        trace_id="t-1",
        task="fix bug",
        status=TaskStatus.RUNNING,
        baseline={"src/app.py": "value = 1\n"},
        pending_tool_call=ToolCall("c1", "apply_patch", {"path": "src/app.py", "search": "1", "replace": "2"}),
        pending_approval_token="approval-1",
    )


def test_checkpoint_roundtrip_preserves_pending_approval(tmp_path):
    store = CheckpointStore(tmp_path / "checkpoints")
    store.save(make_state())
    loaded = store.load("t-1")
    assert loaded.task == "fix bug"
    assert loaded.status is TaskStatus.RUNNING
    assert loaded.pending_tool_call.tool_call_id == "c1"
    assert loaded.pending_approval_token == "approval-1"
    assert loaded.baseline == {"src/app.py": "value = 1\n"}


def test_checkpoint_checksum_detects_tampering(tmp_path):
    store = CheckpointStore(tmp_path / "checkpoints")
    path = store.save(make_state())
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["state"]["task"] = "tampered"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        store.load("t-1")


def test_state_machine_allows_running_to_waiting_and_back():
    state = make_state()
    transition(state, TaskStatus.WAITING_APPROVAL)
    transition(state, TaskStatus.RUNNING)
    assert state.status is TaskStatus.RUNNING


def test_state_machine_rejects_invalid_transition():
    state = make_state()
    transition(state, TaskStatus.COMPLETED)
    with pytest.raises(InvalidTransition):
        transition(state, TaskStatus.RUNNING)


def test_checkpoint_file_is_atomic_and_reloadable(tmp_path):
    store = CheckpointStore(tmp_path / "checkpoints")
    state = make_state()
    store.save(state)
    state.task = "fix bug and verify"
    store.save(state)
    assert store.load("t-1").task == "fix bug and verify"
    assert not list((tmp_path / "checkpoints").glob(".ckpt-*"))


def test_restore_baseline_keeps_diff_after_restart(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("value = 1\n", encoding="utf-8")
    store = CheckpointStore(tmp_path / "checkpoints")

    workspace = Workspace(root)
    state = make_state()
    state.baseline = workspace.snapshot_baseline()
    store.save(state)
    loaded = store.load("t-1")

    workspace.write_text("src/app.py", "value = 2\n", overwrite=True)
    fresh = Workspace(root)
    assert fresh.diff() == ""

    fresh.restore_baseline(loaded.baseline)
    assert "-value = 1" in fresh.diff()
