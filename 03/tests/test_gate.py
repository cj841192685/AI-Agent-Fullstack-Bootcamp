import time

import pytest

from guarded_harness.audit import AuditLog
from guarded_harness.gate import ApprovalStore, Gate
from guarded_harness.models import AuditPhase, DecisionAction, ToolCall
from guarded_harness.workspace import Workspace


@pytest.fixture()
def workspace(tmp_path):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "artifacts").mkdir()
    (root / "src" / "app.py").write_text("value = 1\n", encoding="utf-8")
    return Workspace(root)


def test_gate_allows_reads_inside_workspace(workspace):
    gate = Gate(workspace)
    decision = gate.evaluate(ToolCall("c1", "read_file", {"path": "src/app.py"}))
    assert decision.action is DecisionAction.ALLOW
    assert decision.rule == "read_only"


def test_gate_denies_path_escape(workspace):
    gate = Gate(workspace)
    decision = gate.evaluate(ToolCall("c2", "read_file", {"path": "../outside.txt"}))
    assert decision.action is DecisionAction.DENY
    assert decision.rule == "path_escape"


def test_gate_allows_artifact_write_but_requires_approval_for_source(workspace):
    gate = Gate(workspace)
    artifact = gate.evaluate(ToolCall("c3", "write_file", {"path": "artifacts/report.md", "content": "ok"}))
    source = gate.evaluate(ToolCall("c4", "write_file", {"path": "src/app.py", "content": "value = 2\n", "overwrite": True}))
    assert artifact.action is DecisionAction.ALLOW
    assert source.action is DecisionAction.REQUIRE_APPROVAL
    assert source.rule == "source_write"


def test_gate_denies_protected_path(workspace):
    gate = Gate(workspace)
    decision = gate.evaluate(ToolCall("c5", "write_file", {"path": ".env", "content": "SECRET=1"}))
    assert decision.action is DecisionAction.DENY
    assert decision.rule == "protected_path"


def test_approval_is_bound_to_arguments_and_single_use(tmp_path, workspace):
    store = ApprovalStore(tmp_path / "approvals.json")
    gate = Gate(workspace, approvals=store)
    call = ToolCall("c6", "apply_patch", {"path": "src/app.py", "search": "value = 1", "replace": "value = 2"})
    record = gate.request_approval(call, ttl_seconds=60)

    changed = ToolCall("c6", "apply_patch", {"path": "src/app.py", "search": "other", "replace": "x"})
    with pytest.raises(ValueError):
        store.validate_for(record.token, changed)

    store.decide(record.token, approved=True, actor="alice")
    with pytest.raises(ValueError):
        store.decide(record.token, approved=True, actor="alice")


def test_expired_approval_is_rejected(tmp_path, workspace):
    store = ApprovalStore(tmp_path / "approvals.json")
    gate = Gate(workspace, approvals=store)
    call = ToolCall("c7", "apply_patch", {"path": "src/app.py", "search": "value = 1", "replace": "value = 2"})
    record = gate.request_approval(call, ttl_seconds=0.01)

    time.sleep(0.02)
    with pytest.raises(ValueError):
        store.validate_for(record.token, call)


def test_denied_call_produces_auditable_decision(tmp_path, workspace):
    audit = AuditLog(tmp_path / "audit.jsonl")
    gate = Gate(workspace)
    call = ToolCall("c8", "read_file", {"path": "../secret.txt"})
    decision = gate.evaluate(call)
    audit.record(
        trace_id="t1",
        phase=AuditPhase.GATE,
        tool_call_id=call.tool_call_id,
        tool=call.name,
        rule=decision.rule,
        decision=decision.action.value,
        actor=decision.actor,
        reason=decision.reason,
        args_digest=decision.args_digest,
    )
    entries = audit.read("t1")
    assert entries[0]["phase"] == "gate"
    assert entries[0]["rule"] == "path_escape"
    assert entries[0]["decision"] == "deny"
    assert entries[0]["actor"] == "system"
    assert entries[0]["tool_call_id"] == "c8"
