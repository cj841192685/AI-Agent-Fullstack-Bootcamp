import os
import subprocess
import sys
from pathlib import Path
from threading import Thread

from smolagents import ToolCallingAgent

from guarded_harness.audit import AuditLog
from guarded_harness.harness import GuardedHarness
from guarded_harness.models import AuditPhase
from guarded_harness.smolagents_adapter import build_guarded_agent
from guarded_harness.testing import FakeModel, tool_call_message


def test_audit_records_required_fields_and_hash_chain(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    log.record(
        trace_id="t1",
        phase=AuditPhase.GATE,
        tool_call_id="c1",
        tool="write_file",
        rule="source_write",
        decision="deny",
        actor="gate",
        reason="source writes need approval",
        args_digest="abc",
    )
    log.record(
        trace_id="t1",
        phase=AuditPhase.EXECUTE,
        tool_call_id="c2",
        tool="read_file",
        rule="read_only",
        decision="allow",
        actor="gate",
        reason="ok",
        args_digest="def",
    )
    entries = log.read("t1")
    assert len(entries) == 2
    assert entries[0]["rule"] == "source_write"
    assert entries[0]["decision"] == "deny"
    assert entries[0]["actor"] == "gate"
    assert entries[0]["tool_call_id"] == "c1"
    assert entries[0]["phase"] == "gate"
    assert log.verify_chain()


def test_audit_filters_by_trace(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    for trace in ("a", "b", "a"):
        log.record(
            trace_id=trace,
            phase=AuditPhase.GATE,
            tool_call_id="c",
            tool="read_file",
            rule="read_only",
            decision="allow",
            actor="gate",
        )
    assert len(log.read("a")) == 2
    assert len(log.read("b")) == 1


def test_audit_detects_tampering(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    log.record(
        trace_id="t",
        phase=AuditPhase.GATE,
        tool_call_id="c",
        tool="read_file",
        rule="read_only",
        decision="allow",
        actor="gate",
    )
    text = log.path.read_text(encoding="utf-8").replace('"decision": "allow"', '"decision": "deny"')
    log.path.write_text(text, encoding="utf-8")
    assert not log.verify_chain()


def test_audit_serializes_concurrent_writes(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")

    def write(index: int) -> None:
        log.record(
            trace_id="t",
            phase=AuditPhase.EXECUTE,
            tool_call_id=f"c{index}",
            tool="read_file",
            rule="read_only",
            decision="allow",
            actor="runtime",
        )

    threads = [Thread(target=write, args=(index,)) for index in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(log.read("t")) == 20
    assert log.verify_chain()


def test_cross_process_audit_append_keeps_hash_chain(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    log.record(
        trace_id="xp",
        phase=AuditPhase.START,
        tool_call_id="",
        tool="harness",
        rule="task_started",
        decision="allow",
        actor="process1",
    )
    code = (
        "import sys; from guarded_harness.audit import AuditLog; "
        "from guarded_harness.models import AuditPhase; "
        "AuditLog(sys.argv[1]).record(trace_id='xp', phase=AuditPhase.GATE, tool_call_id='sub-1', "
        "tool='read_file', rule='protected_path', decision='deny', actor='process2')"
    )
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    subprocess.run([sys.executable, "-c", code, str(path)], check=True, env=env)

    entries = log.read("xp")
    assert len(entries) == 2 and entries[1]["tool_call_id"] == "sub-1"
    assert entries[1]["prev_hash"] == entries[0]["hash"]
    assert log.verify_chain()


def test_toolcalling_agent_original_ids_flow_to_gate_and_audit(business):
    script = [
        tool_call_message("orig-deny-001", "read_file", {"path": "../escape"}),
        tool_call_message("orig-schema-002", "read_file", {"path": 123}),
        tool_call_message("orig-unknown-003", "arbitrary_shell", {"cmd": "ls"}),
        tool_call_message("orig-final-004", "final_answer", {"answer": "claimed done"}),
        tool_call_message("orig-final-005", "final_answer", {"answer": "still done"}),
    ]
    h = GuardedHarness(business, max_steps=5)
    result = h.run("original id audit", model=FakeModel(script), trace_id="ids-trace")

    agent = build_guarded_agent(h, FakeModel(script))
    assert isinstance(agent, ToolCallingAgent)

    gate_entries = [e for e in h.audit.read("ids-trace") if e["phase"] == "gate"]
    by_id = {e["tool_call_id"]: e for e in gate_entries}
    expected = {
        "orig-deny-001": "path_escape",
        "orig-schema-002": "schema_type",
        "orig-unknown-003": "unknown_tool",
        "orig-final-004": "final_answer",
        "orig-final-005": "final_answer",
    }
    for call_id, rule in expected.items():
        assert call_id in by_id, f"missing Gate audit for original ChatMessageToolCall.id {call_id}"
        assert by_id[call_id]["rule"] == rule
        assert by_id[call_id]["decision"] in {"allow", "deny"}
        assert by_id[call_id]["actor"]

    complete_entries = [e for e in h.audit.read("ids-trace") if e["phase"] == "complete"]
    assert [e["tool_call_id"] for e in complete_entries] == ["orig-final-004", "orig-final-005"]
    assert all(e["decision"] == "deny" and e["rule"] == "completion_contract" for e in complete_entries)
    assert result.state.status.value == "failed"
