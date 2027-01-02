"""离线入口的转账审批、执行脱敏与审计关联验收（所有调用经 ToolRuntime.invoke）。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from dataclasses import asdict

import pytest

import tool_governance_demo as demo


@pytest.fixture(autouse=True)
def isolated_accounts() -> Iterator[None]:
    snapshot = dict(demo.ACCOUNTS)
    demo.reset_side_effects()
    yield
    demo.ACCOUNTS.clear()
    demo.ACCOUNTS.update(snapshot)


def test_run_offline_demo_prints_transfer_approval_chain_and_linked_audit(capsys: pytest.CaptureFixture[str]) -> None:
    asyncio.run(demo.run_offline_demo())
    out = capsys.readouterr().out
    lines = [json.loads(line) for line in out.strip().splitlines()]

    unapproved = next(item for item in lines if item.get("step") == "transfer_unapproved")["result"]
    executed = next(item for item in lines if item.get("step") == "transfer_executed")["result"]
    audits = [item["audit"] for item in lines if item.get("step") == "transfer_audit"]

    assert unapproved["action"] == "confirm"
    assert unapproved["code"] == "APPROVAL_REQUIRED"
    assert unapproved["ok"] is False
    assert executed["ok"] is True
    assert executed["code"] == "OK"
    assert executed["content"]["from"] == "ACC-A-****3456"
    assert executed["content"]["to"] == "ACC-A-****4321"
    assert executed["content"]["amount"] == 200.0
    assert "ACC-A-123456" not in out
    assert "ACC-A-654321" not in out

    assert [(item["phase"], item["decision"], item["code"]) for item in audits] == [
        ("decision", "confirm", "APPROVAL_REQUIRED"),
        ("decision", "allow", "APPROVED"),
        ("execution", "executed", "OK"),
    ]
    for item in audits:
        assert item["trace_id"] == "trace_transfer_demo"
        assert item["tool_call_id"] in (unapproved["tool_call_id"], executed["tool_call_id"])
    assert audits[1]["tool_call_id"] == audits[2]["tool_call_id"] == executed["tool_call_id"]


def test_run_transfer_demo_keeps_audit_balance_and_approval_consistent() -> None:
    runtime, approvals, audit = demo.build_runtime()
    before = dict(demo.ACCOUNTS)
    result = asyncio.run(demo.run_transfer_demo(runtime, approvals, audit))
    audit_records = [asdict(item) for item in audit.records]

    assert result["pending"]["ok"] is False
    assert result["executed"]["ok"] is True
    assert demo.ACCOUNTS[("tenant_a", "ACC-A-123456")] == before[("tenant_a", "ACC-A-123456")] - 200.0
    assert demo.ACCOUNTS[("tenant_a", "ACC-A-654321")] == before[("tenant_a", "ACC-A-654321")] + 200.0
    assert result["executed"]["content"]["txn_id"] == "r_exec"
    linked = [
        item for item in audit_records
        if item["tool_call_id"] == result["executed"]["tool_call_id"]
    ]
    assert [(item["phase"], item["code"]) for item in linked] == [
        ("decision", "APPROVED"),
        ("execution", "OK"),
    ]
    assert all(item["trace_id"] == "trace_transfer_demo" for item in result["audits"])
