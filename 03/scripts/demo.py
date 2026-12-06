"""运行确定性演示，生成运行、审计、Checkpoint 恢复与关键场景证据。"""

from __future__ import annotations

import json
from pathlib import Path

from guarded_harness.harness import GuardedHarness, ScriptedProposer
from guarded_harness.models import AgentAction
from guarded_harness.workspace import Workspace
from support import build_workspace, contract, step_report

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts"
DEMO = ROOT / "demo_workspace"
SCENARIOS = ROOT / "demo_scenarios"


def run_main_demo() -> tuple[GuardedHarness, dict[str, object]]:
    workspace = build_workspace(DEMO)
    first = [
        AgentAction.tool("deny-1", "write_file", path="../escape.txt", content="nope"),
        AgentAction.tool("patch-1", "apply_patch", path="src/app.py", search="value = 1", replace="value = 2"),
    ]
    paused_harness = GuardedHarness(
        workspace,
        proposer=ScriptedProposer(first),
        completion=contract(),
        max_steps=12,
    )
    paused = paused_harness.run("修复会话过期判断并验证", trace_id="demo-run")
    checkpoint = paused_harness.checkpoints.load(paused.state.trace_id)
    before = {
        "status": checkpoint.status.value,
        "step_index": checkpoint.step_index,
        "pending_tool_call": checkpoint.pending_tool_call.to_dict() if checkpoint.pending_tool_call else None,
        "pending_approval_token": checkpoint.pending_approval_token,
        "baseline_files": len(checkpoint.baseline),
    }

    rest = [
        AgentAction.tool("report-1", "write_file", path="artifacts/report.md", content="# Login fix\n\nvalue changed to 2.\n"),
        AgentAction.tool("test-target", "run_tests", scope="target"),
        AgentAction.tool("test-boundary", "run_tests", scope="boundary"),
        AgentAction.tool("test-regression", "run_tests", scope="regression"),
        AgentAction.final("fixed and verified"),
    ]
    resumed_harness = GuardedHarness(
        Workspace(DEMO),
        proposer=ScriptedProposer(rest),
        completion=contract(),
        max_steps=12,
    )
    result = resumed_harness.resume(checkpoint, approved=True, actor="alice")
    audit_entries = resumed_harness.audit.read(result.state.trace_id)
    assert resumed_harness.audit.verify_chain()

    run_record = {
        "trace_id": result.state.trace_id,
        "task": result.state.task,
        "status": result.state.status.value,
        "stop_reason": result.stop_reason.value if result.stop_reason else None,
        "completion": {
            "ok": result.completion.ok if result.completion else None,
            "missing": result.completion.missing if result.completion else [],
            "stale_evidence": result.completion.stale_evidence if result.completion else [],
            "reason": result.completion.reason if result.completion else "",
        },
        "steps": step_report(resumed_harness),
        "diff": resumed_harness.workspace.diff(),
        "audit_entries": len(audit_entries),
        "test_evidence": {
            scope: {
                "passed": evidence.passed,
                "exit_code": evidence.exit_code,
                "source_digest": evidence.source_digest,
            }
            for scope, evidence in result.state.evidence.items()
        },
    }
    resume_record = {
        "trace_id": result.state.trace_id,
        "before": before,
        "approval": {"actor": "alice", "approved": True},
        "after": {
            "status": result.state.status.value,
            "stop_reason": result.stop_reason.value if result.stop_reason else None,
            "step_index": result.state.step_index,
            "diff_has_source_change": "-value = 1" in resumed_harness.workspace.diff(),
        },
    }

    (OUT / "demo_run.json").write_text(json.dumps(run_record, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "demo_resume.json").write_text(json.dumps(resume_record, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "demo_audit.jsonl").write_text(
        "\n".join(json.dumps(entry, ensure_ascii=False) for entry in audit_entries) + "\n",
        encoding="utf-8",
    )
    return resumed_harness, run_record


def run_scenarios() -> list[dict[str, object]]:
    contract_instance = contract()

    fake_workspace = build_workspace(SCENARIOS / "fake_completion")
    fake = GuardedHarness(
        fake_workspace,
        proposer=ScriptedProposer([AgentAction.final("done")]),
        completion=contract_instance,
        max_steps=3,
    )
    fake_result = fake.run("只声明完成，不产出证据")

    stale_workspace = build_workspace(SCENARIOS / "stale_evidence")
    stale_actions = [
        AgentAction.tool("t1", "run_tests", scope="target"),
        AgentAction.tool("t2", "run_tests", scope="boundary"),
        AgentAction.tool("t3", "run_tests", scope="regression"),
        AgentAction.tool("p1", "apply_patch", path="src/app.py", search="value = 1", replace="value = 2"),
        AgentAction.final("done"),
    ]
    stale = GuardedHarness(
        stale_workspace,
        proposer=ScriptedProposer(stale_actions),
        completion=contract_instance,
        max_steps=8,
    )
    stale_paused = stale.run("测试通过后修改源码")
    stale_result = stale.approve(stale_paused.approval.token, approved=True, actor="alice")

    budget_workspace = build_workspace(SCENARIOS / "max_steps")
    budget = GuardedHarness(
        budget_workspace,
        proposer=ScriptedProposer([AgentAction.tool("r1", "read_file", path="src/app.py")]),
        completion=contract_instance,
        max_steps=1,
    )
    budget_result = budget.run("只允许一轮")

    scenarios = [
        {
            "scenario": "模型声称完成但无交付物",
            "status": fake_result.state.status.value,
            "stop_reason": fake_result.stop_reason.value if fake_result.stop_reason else None,
            "completion_missing": fake_result.state.completion_missing,
        },
        {
            "scenario": "测试通过后修改源码",
            "status": stale_result.state.status.value,
            "stop_reason": stale_result.stop_reason.value if stale_result.stop_reason else None,
            "stale_evidence": stale_result.completion.stale_evidence if stale_result.completion else [],
        },
        {
            "scenario": "达到最大轮数",
            "status": budget_result.state.status.value,
            "stop_reason": budget_result.stop_reason.value if budget_result.stop_reason else None,
        },
    ]
    (OUT / "demo_scenarios.json").write_text(json.dumps(scenarios, ensure_ascii=False, indent=2), encoding="utf-8")
    return scenarios


def main() -> None:
    OUT.mkdir(exist_ok=True)
    harness, run_record = run_main_demo()

    print(f"trace={run_record['trace_id']} status={run_record['status']} stop={run_record['stop_reason']}")
    print("step  tool_call  tool          gate                         approval                 result")
    for row in run_record["steps"]:
        gate = row["gate"]
        approval = row["approval"]
        result = row["status"] if row["ok"] is None else f"{row['status']} ok={row['ok']}"
        print(f"{row['index']:<5} {row['tool_call_id']:<10} {row['tool']:<13} {gate:<28} {approval:<24} {result}")
    print(f"audit={run_record['audit_entries']} diff_lines={len(str(run_record['diff']).splitlines())}")

    scenarios = run_scenarios()
    for scenario in scenarios:
        print(f"{scenario['scenario']}: status={scenario['status']} stop={scenario['stop_reason']}")


if __name__ == "__main__":
    main()
