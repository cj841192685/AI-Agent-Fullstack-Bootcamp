import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from guarded_harness.audit import AuditLog
from guarded_harness.gate import ApprovalStore, Gate
from guarded_harness.models import AuditPhase, DecisionAction, ToolCall
from guarded_harness.workspace import SandboxViolation, Workspace


@pytest.fixture()
def workspace(tmp_path):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "artifacts").mkdir()
    (root / "tests").mkdir()
    (root / "src" / "app.py").write_text("value = 1\n", encoding="utf-8")
    (root / "tests" / "test_app.py").write_text("def test_app():\n    assert value_ok()\n", encoding="utf-8")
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


def test_gate_requires_approval_for_both_source_and_artifact_writes(workspace):
    gate = Gate(workspace)
    artifact = gate.evaluate(ToolCall("c3", "write_file", {"path": "artifacts/report.md", "content": "ok"}))
    source = gate.evaluate(
        ToolCall("c4", "write_file", {"path": "src/app.py", "content": "value = 2\n", "overwrite": True})
    )
    assert artifact.action is DecisionAction.REQUIRE_APPROVAL
    assert source.action is DecisionAction.REQUIRE_APPROVAL
    assert artifact.rule == "write_approval" and source.rule == "write_approval"

    approved = gate.request_approval(
        ToolCall("c3", "write_file", {"path": "artifacts/report.md", "content": "ok"}),
        run_id="run-gate",
        task="写产物",
    )
    store_record = gate.approvals.decide(approved.token, approved=True, actor="human")
    assert store_record.approved is True
    allowed_artifact = gate.evaluate(
        ToolCall("c3", "write_file", {"path": "artifacts/report.md", "content": "ok"}),
        approval_token=approved.token,
        task="写产物",
        run_id="run-gate",
    )
    wrong_run_artifact = gate.evaluate(
        ToolCall("c3", "write_file", {"path": "artifacts/report.md", "content": "ok"}),
        approval_token=approved.token,
        task="写产物",
        run_id="another-run",
    )
    assert allowed_artifact.action is DecisionAction.ALLOW
    assert wrong_run_artifact.action is DecisionAction.DENY and wrong_run_artifact.rule == "approval_invalid"


@pytest.mark.parametrize(
    "path",
    [".env", ".env.local", "keys/server.pem", "keys/private.key", "id_rsa", "secrets/token.txt", ".git/config"],
)
def test_gate_and_workspace_share_sensitive_read_write_rules(workspace, path):
    gate = Gate(workspace)
    read_decision = gate.evaluate(ToolCall("sr", "read_file", {"path": path}))
    write_decision = gate.evaluate(ToolCall("sw", "write_file", {"path": path, "content": "x"}))
    assert read_decision.action is DecisionAction.DENY and read_decision.rule == "protected_path"
    assert write_decision.action is DecisionAction.DENY and write_decision.rule == "protected_path"
    with pytest.raises(SandboxViolation) as read_exc:
        workspace.read_text(path)
    assert read_exc.value.rule == "protected_path"
    with pytest.raises(SandboxViolation) as write_exc:
        workspace.write_text(path, "x", overwrite=True)
    assert write_exc.value.rule == "protected_path"


def test_gate_schema_rejects_missing_required_and_additional_properties(workspace):
    gate = Gate(workspace)
    missing = gate.evaluate(ToolCall("m1", "read_file", {}))
    extra = gate.evaluate(ToolCall("m2", "read_file", {"path": "src/app.py", "shell": "sh"}))
    missing_content = gate.evaluate(ToolCall("m3", "write_file", {"path": "artifacts/a.md"}))
    assert missing.action is DecisionAction.DENY and missing.rule == "schema_required"
    assert extra.action is DecisionAction.DENY and extra.rule == "schema_additional_properties"
    assert missing_content.action is DecisionAction.DENY and missing_content.rule == "schema_required"


def test_gate_schema_rejects_wrong_types_and_bool_integer_confusion(workspace):
    gate = Gate(workspace)
    bad_path_type = gate.evaluate(ToolCall("t1", "read_file", {"path": 123}))
    bad_bool_limit = gate.evaluate(ToolCall("t2", "list_files", {"limit": True}))
    bad_command_shape = gate.evaluate(ToolCall("t3", "run_command", {"command": "python -m pytest"}))
    non_dict = gate.evaluate(ToolCall("t4", "read_file", "src/app.py"))
    assert bad_path_type.rule == "schema_type" and bad_path_type.action is DecisionAction.DENY
    assert bad_bool_limit.rule == "schema_type" and bad_bool_limit.action is DecisionAction.DENY
    assert bad_command_shape.rule == "schema_type" and bad_command_shape.action is DecisionAction.DENY
    assert non_dict.rule == "schema_type" and non_dict.action is DecisionAction.DENY


def test_gate_schema_rejects_enum_and_range_violations(workspace):
    gate = Gate(workspace)
    bad_enum = gate.evaluate(ToolCall("e1", "run_tests", {"scope": "all; touch pwned"}))
    low_range = gate.evaluate(ToolCall("e2", "list_files", {"limit": 0}))
    high_range = gate.evaluate(ToolCall("e3", "list_files", {"limit": 99999}))
    assert bad_enum.action is DecisionAction.DENY and bad_enum.rule == "schema_enum"
    assert low_range.action is DecisionAction.DENY and low_range.rule == "schema_range"
    assert high_range.action is DecisionAction.DENY and high_range.rule == "schema_range"


def test_command_policy_checks_full_command_and_targets_not_only_program_name(workspace):
    gate = Gate(workspace)
    ok_cmd = gate.evaluate(
        ToolCall("cmd1", "run_command", {"command": ["python", "-m", "pytest", "-q", "tests/test_app.py"]})
    )
    assert ok_cmd.action is DecisionAction.REQUIRE_APPROVAL and ok_cmd.rule == "command_approval"

    bad_commands = [
        ["sh", "-c", "echo hi"],
        ["python", "-c", "print('x')"],
        ["python3", "src/app.py"],
        ["pytest", "-q"],
        ["python", "-m", "pytest", "-k", "x"],
        ["python", "-m", "pytest", "-o", "addopts=--help"],
        ["python", "-m", "pytest", "src/app.py"],
        ["python", "-m", "pytest", "tests/missing_file.py"],
    ]
    for index, cmd in enumerate(bad_commands):
        decision = gate.evaluate(ToolCall(f"badcmd{index}", "run_command", {"command": cmd}))
        assert decision.action is DecisionAction.DENY, cmd
        assert decision.rule == "command_not_allowed", cmd

    escape_target = gate.evaluate(ToolCall("esc", "run_command", {"command": ["python", "-m", "pytest", "../x"]}))
    assert escape_target.action is DecisionAction.DENY and escape_target.rule == "path_escape"


def test_unknown_tool_is_denied(workspace):
    decision = Gate(workspace).evaluate(ToolCall("u1", "delete_everything", {"path": "."}))
    assert decision.action is DecisionAction.DENY and decision.rule == "unknown_tool"


def test_consecutive_repeat_detection_ignores_non_consecutive_history(workspace):
    gate = Gate(workspace, repeat_threshold=3)
    target = ToolCall("r3", "read_file", {"path": "src/app.py"})
    other = ToolCall("x", "list_files", {"directory": "."})
    same = ToolCall("r2", "read_file", {"path": "src/app.py"})
    first = ToolCall("r1", "read_file", {"path": "src/app.py"})

    non_consecutive = gate.evaluate(target, history=[first, same, other])
    consecutive = gate.evaluate(target, history=[other, first, same])
    assert non_consecutive.action is DecisionAction.ALLOW
    assert consecutive.action is DecisionAction.DENY and consecutive.rule == "repeated_action"


def test_approval_bound_to_task_tool_call_args_expiry_and_decided_once(tmp_path, workspace):
    store = ApprovalStore(tmp_path / "approvals.json")
    gate = Gate(workspace, approvals=store)
    call = ToolCall("c6", "apply_patch", {"path": "src/app.py", "search": "value = 1", "replace": "value = 2"})
    record = gate.request_approval(call, run_id="run-a", task="修复会话 A", ttl_seconds=60)

    assert record.run_id == "run-a"
    assert store.validate_for(record.token, call, run_id="run-a", task="修复会话 A").token == record.token
    with pytest.raises(ValueError, match="run"):
        store.validate_for(record.token, call, run_id="run-b", task="修复会话 A")
    with pytest.raises(ValueError, match="task"):
        store.validate_for(record.token, call, run_id="run-a", task="另一个任务")
    with pytest.raises(ValueError, match="different tool"):
        store.validate_for(
            record.token, ToolCall("c6", "write_file", call.arguments), run_id="run-a", task="修复会话 A"
        )
    with pytest.raises(ValueError, match="tool call"):
        store.validate_for(
            record.token, ToolCall("other-id", call.name, call.arguments), run_id="run-a", task="修复会话 A"
        )
    with pytest.raises(ValueError, match="arguments"):
        store.validate_for(
            record.token,
            ToolCall("c6", call.name, {"path": "src/app.py", "search": "other", "replace": "x"}),
            run_id="run-a",
            task="修复会话 A",
        )

    store.decide(record.token, approved=True, actor="alice")
    with pytest.raises(ValueError, match="already"):
        store.decide(record.token, approved=True, actor="alice")
    with pytest.raises(ValueError, match="run"):
        store.consume(record.token, call, run_id="run-b", task="修复会话 A")
    consumed = store.consume(record.token, call, run_id="run-a", task="修复会话 A")
    assert consumed.used is True and consumed.run_id == "run-a"

    short = gate.request_approval(
        ToolCall("c7", "apply_patch", call.arguments), run_id="run-a", task="修复会话 A", ttl_seconds=0.01
    )
    time.sleep(0.03)
    with pytest.raises(ValueError, match="expired"):
        store.validate_for(short.token, ToolCall("c7", "apply_patch", call.arguments), run_id="run-a", task="修复会话 A")


def test_approval_cross_process_binding_decision_and_single_consume(tmp_path, workspace):
    store = ApprovalStore(tmp_path / "approvals.json")
    call = ToolCall("xp-call-1", "apply_patch", {"path": "src/app.py", "search": "1", "replace": "2"})
    record = store.issue(call, run_id="xp-run-1", task="跨进程任务", ttl_seconds=60)
    assert record.run_id == "xp-run-1"

    script = """
import sys
from guarded_harness.gate import ApprovalStore
from guarded_harness.models import ToolCall

store = ApprovalStore(sys.argv[1])
call = ToolCall("xp-call-1", "apply_patch", {"path": "src/app.py", "search": "1", "replace": "2"})
mode = sys.argv[2]
if mode == "validate":
    try:
        store.validate_for(sys.argv[3], call, run_id="xp-run-1", task="错误任务")
    except ValueError:
        pass
    else:
        raise SystemExit("wrong task accepted")
    try:
        store.validate_for(sys.argv[3], call, run_id="xp-run-2", task="跨进程任务")
    except ValueError:
        pass
    else:
        raise SystemExit("wrong run accepted")
    reloaded = store.validate_for(sys.argv[3], call, run_id="xp-run-1", task="跨进程任务")
    if reloaded.run_id != "xp-run-1":
        raise SystemExit("persisted run_id missing")
    store.decide(sys.argv[3], approved=True, actor="subprocess-alice")
elif mode == "consume":
    store.consume(sys.argv[3], call, run_id="xp-run-1", task="跨进程任务")
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    subprocess.run(
        [sys.executable, "-c", script, str(store.path), "validate", record.token],
        check=True,
        cwd=str(tmp_path),
        env=env,
    )
    reloaded = ApprovalStore(store.path).get(record.token)
    assert reloaded.approved is True and reloaded.actor == "subprocess-alice" and reloaded.used is False

    subprocess.run(
        [sys.executable, "-c", script, str(store.path), "consume", record.token],
        check=True,
        cwd=str(tmp_path),
        env=env,
    )
    assert ApprovalStore(store.path).get(record.token).used is True
    with pytest.raises(ValueError, match="used"):
        store.consume(record.token, call, run_id="xp-run-1", task="跨进程任务")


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


def test_persisted_approval_json_and_cross_run_token_reuse_rejected(tmp_path, workspace):
    import json as json_mod

    from guarded_harness.models import TaskStatus
    from guarded_harness.harness import GuardedHarness

    call_args = {"path": "src/app.py", "content": "value = 3\n", "overwrite": True}
    h1 = GuardedHarness(workspace)
    h1.start("相同任务文本", trace_id="run-alpha")
    token_record = h1.gate.request_approval(
        ToolCall("shared-call", "write_file", call_args),
        run_id=h1.state.run_id,
        task=h1.state.task,
    )
    raw_json = json_mod.loads((workspace.root / ".harness" / "approvals.json").read_text(encoding="utf-8"))
    persisted = raw_json[token_record.token]
    assert persisted["run_id"] == "run-alpha" and persisted["task_digest"]

    h2 = GuardedHarness(workspace)
    h2.start("相同任务文本", trace_id="run-beta")
    assert h2.state.run_id != token_record.run_id and h2.state.status is TaskStatus.RUNNING

    tool_call = ToolCall("shared-call", "write_file", call_args)
    decision = h2.gate.evaluate(
        tool_call,
        task=h2.state.task,
        run_id=h2.state.run_id,
        approval_token=token_record.token,
    )
    assert decision.action is DecisionAction.DENY and decision.rule == "approval_invalid"
    with pytest.raises(ValueError, match="run"):
        h2.gate.approvals.consume(token_record.token, tool_call, run_id=h2.state.run_id, task=h2.state.task)
