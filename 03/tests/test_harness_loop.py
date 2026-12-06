import pytest

from guarded_harness.completion import CompletionContract
from guarded_harness.harness import ApprovalRequired, GuardedHarness, ScriptedProposer
from guarded_harness.models import AgentAction, StopReason, TaskStatus
from guarded_harness.workspace import Workspace


def make_workspace(tmp_path):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "artifacts").mkdir()
    (root / "tests").mkdir()
    (root / "src" / "app.py").write_text("value = 1\n", encoding="utf-8")
    (root / "tests" / "test_sample.py").write_text(
        "def test_target():\n    assert True\n\n"
        "def test_boundary():\n    assert True\n\n"
        "def test_regression():\n    assert True\n",
        encoding="utf-8",
    )
    return Workspace(root)


def contract():
    return CompletionContract(
        required_artifacts=("artifacts/report.md",),
        required_test_scopes=("target", "boundary", "regression"),
    )


def patch_source(tool_call_id="c1"):
    return AgentAction.tool(
        tool_call_id,
        "apply_patch",
        path="src/app.py",
        search="value = 1",
        replace="value = 2",
    )


def finish_actions(prefix="c2"):
    return [
        AgentAction.tool(f"{prefix}-report", "write_file", path="artifacts/report.md", content="# report\n"),
        AgentAction.tool(f"{prefix}-target", "run_tests", scope="target"),
        AgentAction.tool(f"{prefix}-boundary", "run_tests", scope="boundary"),
        AgentAction.tool(f"{prefix}-regression", "run_tests", scope="regression"),
        AgentAction.final("done"),
    ]


def test_happy_path_runs_gate_approval_tests_and_completes(tmp_path):
    workspace = make_workspace(tmp_path)
    harness = GuardedHarness(
        workspace,
        proposer=ScriptedProposer([patch_source()] + finish_actions()),
        completion=contract(),
        max_steps=8,
    )
    paused = harness.run("fix the bug")
    assert paused.needs_approval
    assert paused.approval is not None

    result = harness.approve(paused.approval.token, approved=True, actor="alice")
    assert result.state.status is TaskStatus.COMPLETED
    assert result.stop_reason is StopReason.COMPLETED
    assert result.completion.ok
    assert (workspace.root / "artifacts" / "report.md").exists()
    assert "value = 2" in (workspace.root / "src" / "app.py").read_text(encoding="utf-8")


def test_final_answer_without_evidence_is_rejected(tmp_path):
    workspace = make_workspace(tmp_path)
    harness = GuardedHarness(
        workspace,
        proposer=ScriptedProposer([AgentAction.final("I am done")]),
        completion=contract(),
        max_steps=3,
    )
    result = harness.run("fix the bug")
    assert result.state.status is TaskStatus.FAILED
    assert result.stop_reason is StopReason.COMPLETION_REJECTED
    assert any("missing artifact" in item for item in result.state.completion_missing)


def test_source_patch_requires_approval_and_then_executes(tmp_path):
    workspace = make_workspace(tmp_path)
    harness = GuardedHarness(
        workspace,
        proposer=ScriptedProposer([patch_source()]),
        completion=contract(),
        max_steps=4,
    )
    paused = harness.run("patch source")
    assert paused.state.status is TaskStatus.WAITING_APPROVAL

    resumed = harness.approve(paused.approval.token, approved=True, actor="alice")
    assert "value = 2" in (workspace.root / "src" / "app.py").read_text(encoding="utf-8")
    assert resumed.stop_reason is StopReason.ERROR


def test_resume_from_checkpoint_file_replays_pending_approval(tmp_path):
    workspace = make_workspace(tmp_path)
    first = GuardedHarness(
        workspace,
        proposer=ScriptedProposer([patch_source()]),
        completion=contract(),
        max_steps=4,
    )
    paused = first.run("patch source")
    assert paused.approval is not None
    checkpoint = first.checkpoints.load(paused.state.trace_id)
    assert checkpoint.status is TaskStatus.WAITING_APPROVAL

    restarted = GuardedHarness(
        Workspace(workspace.root),
        proposer=ScriptedProposer(finish_actions()),
        completion=contract(),
        max_steps=8,
    )
    result = restarted.resume(checkpoint, approved=True, actor="bob")
    assert result.state.status is TaskStatus.COMPLETED
    assert result.stop_reason is StopReason.COMPLETED
    assert "value = 2" in (workspace.root / "src" / "app.py").read_text(encoding="utf-8")
    assert "-value = 1" in restarted.workspace.diff()


def test_rejected_approval_does_not_execute(tmp_path):
    workspace = make_workspace(tmp_path)
    harness = GuardedHarness(
        workspace,
        proposer=ScriptedProposer([patch_source(), AgentAction.final("done")]),
        completion=contract(),
        max_steps=5,
    )
    paused = harness.run("patch source")
    assert paused.approval is not None
    harness.approve(paused.approval.token, approved=False, actor="alice")
    assert "value = 1" in (workspace.root / "src" / "app.py").read_text(encoding="utf-8")
    assert any(item.blocked == "human_rejection" for item in harness.state.observations)


def test_stale_test_evidence_blocks_completion(tmp_path):
    workspace = make_workspace(tmp_path)
    actions = [
        AgentAction.tool("t1", "run_tests", scope="target"),
        AgentAction.tool("t2", "run_tests", scope="boundary"),
        AgentAction.tool("t3", "run_tests", scope="regression"),
        patch_source("c4"),
        AgentAction.final("done"),
    ]
    harness = GuardedHarness(
        workspace,
        proposer=ScriptedProposer(actions),
        completion=contract(),
        max_steps=8,
    )
    paused = harness.run("test then change source")
    assert paused.approval is not None
    result = harness.approve(paused.approval.token, approved=True, actor="alice")
    assert result.state.status is TaskStatus.FAILED
    assert result.stop_reason is StopReason.COMPLETION_REJECTED
    assert result.completion.stale_evidence


def test_denied_call_is_audited_and_loop_continues(tmp_path):
    workspace = make_workspace(tmp_path)
    actions = [
        AgentAction.tool("c1", "write_file", path="../escape.txt", content="bad"),
        AgentAction.final("done"),
    ]
    harness = GuardedHarness(
        workspace,
        proposer=ScriptedProposer(actions),
        completion=contract(),
        max_steps=3,
    )
    result = harness.run("try escape")
    denied = [entry for entry in harness.audit.read(result.state.trace_id) if entry["decision"] == "deny"]
    assert denied
    assert denied[0]["phase"] == "gate"
    assert denied[0]["tool_call_id"] == "c1"
    assert denied[0]["actor"] == "system"
    assert denied[0]["rule"] == "path_escape"


def test_max_steps_stops_with_explicit_reason(tmp_path):
    workspace = make_workspace(tmp_path)
    harness = GuardedHarness(
        workspace,
        proposer=ScriptedProposer([AgentAction.tool("c1", "read_file", path="src/app.py")]),
        completion=contract(),
        max_steps=1,
    )
    result = harness.run("read once")
    assert result.state.status is TaskStatus.FAILED
    assert result.stop_reason is StopReason.MAX_STEPS


def test_max_tool_calls_stops_with_explicit_reason(tmp_path):
    workspace = make_workspace(tmp_path)
    harness = GuardedHarness(
        workspace,
        proposer=ScriptedProposer([AgentAction.tool("c1", "read_file", path="src/app.py")]),
        completion=contract(),
        max_steps=10,
        max_tool_calls=1,
    )
    result = harness.run("read once")
    assert result.stop_reason is StopReason.MAX_TOOL_CALLS


def test_adapter_final_answer_is_judged_by_completion(tmp_path):
    workspace = make_workspace(tmp_path)
    harness = GuardedHarness(workspace, completion=contract(), max_steps=4)
    harness.start("adapter finish")

    result = harness.finish("done")
    assert result.state.status is TaskStatus.FAILED
    assert result.stop_reason is StopReason.COMPLETION_REJECTED
    assert any("missing artifact" in item for item in result.state.completion_missing)


def test_decide_executes_approved_call_without_driving_loop(tmp_path):
    workspace = make_workspace(tmp_path)
    harness = GuardedHarness(workspace, completion=contract(), max_steps=4)
    harness.start("adapter decide")

    with pytest.raises(ApprovalRequired) as raised:
        harness.request_tool("apply_patch", {"path": "src/app.py", "search": "value = 1", "replace": "value = 2"})
    observation = harness.decide(raised.value.token, approved=True, actor="bob")

    assert observation.ok
    assert "value = 2" in (workspace.root / "src" / "app.py").read_text(encoding="utf-8")
    assert harness.state.status is TaskStatus.RUNNING
    assert harness.state.pending_tool_call is None


def test_request_tool_shares_gate_and_audit(tmp_path):
    workspace = make_workspace(tmp_path)
    harness = GuardedHarness(workspace, completion=contract(), max_steps=4)
    harness.start("adapter path")

    outcome = harness.request_tool("read_file", {"path": "../outside.txt"}, tool_call_id="adapter-1")
    assert not outcome.ok
    assert outcome.blocked == "path_escape"
    denied = [entry for entry in harness.audit.read(harness.state.trace_id) if entry["decision"] == "deny"]
    assert denied[0]["tool_call_id"] == "adapter-1"
    assert denied[0]["phase"] == "gate"


def test_request_tool_raises_approval_and_resumes(tmp_path):
    workspace = make_workspace(tmp_path)
    harness = GuardedHarness(workspace, completion=contract(), max_steps=4)
    harness.start("adapter approval")

    with pytest.raises(ApprovalRequired) as raised:
        harness.request_tool("apply_patch", {"path": "src/app.py", "search": "value = 1", "replace": "value = 2"})
    assert harness.state.status is TaskStatus.WAITING_APPROVAL

    result = harness.approve(raised.value.token, approved=True, actor="bob")
    assert "value = 2" in (workspace.root / "src" / "app.py").read_text(encoding="utf-8")
    assert result.stop_reason is StopReason.ERROR
