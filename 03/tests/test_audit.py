from threading import Thread

from guarded_harness.audit import AuditLog
from guarded_harness.models import AuditPhase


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
