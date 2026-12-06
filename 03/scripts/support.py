"""演示和真实模型运行共用的工作区与报告工具。"""

from __future__ import annotations

import shutil
from pathlib import Path

from guarded_harness.completion import CompletionContract
from guarded_harness.harness import GuardedHarness
from guarded_harness.workspace import Workspace


def build_workspace(root: Path) -> Workspace:
    if root.exists():
        shutil.rmtree(root)
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "artifacts").mkdir()
    (root / "src" / "app.py").write_text("value = 1\n", encoding="utf-8")
    (root / "tests" / "test_sample.py").write_text(
        "def test_target():\n    assert True\n\n"
        "def test_boundary():\n    assert True\n\n"
        "def test_regression():\n    assert True\n",
        encoding="utf-8",
    )
    return Workspace(root)


def contract() -> CompletionContract:
    return CompletionContract(
        required_artifacts=("artifacts/report.md",),
        required_test_scopes=("target", "boundary", "regression"),
    )


def step_report(harness: GuardedHarness) -> list[dict[str, object]]:
    approvals = {
        entry["tool_call_id"]: entry
        for entry in harness.audit.read()
        if entry["phase"] == "approval"
    }
    rows = []
    for step in harness.state.steps:
        approval = approvals.get(step.tool_call.tool_call_id) if step.tool_call else None
        rows.append(
            {
                "index": step.index,
                "tool_call_id": step.tool_call.tool_call_id if step.tool_call else "",
                "tool": step.tool_call.name if step.tool_call else "final_answer",
                "gate": f"{step.decision.rule}/{step.decision.action.value}" if step.decision else "",
                "approval": f"{approval['decision']} by {approval['actor']}" if approval else "",
                "status": step.status.value,
                "ok": step.observation.ok if step.observation else None,
                "error": step.observation.error if step.observation else "",
            }
        )
    return rows
