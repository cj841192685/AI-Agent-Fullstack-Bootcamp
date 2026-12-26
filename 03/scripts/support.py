"""演示和测试共用的真实业务工作区、断言测试与步骤报告。"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from guarded_harness.completion import CompletionContract
from guarded_harness.harness import GuardedHarness, HarnessResult
from guarded_harness.workspace import Workspace

PATCH_SEARCH = "return now >= expires_at"
PATCH_REPLACE = "return issued_at <= now < expires_at"

APP_BUGGY = '''def is_session_valid(now: float, issued_at: float, ttl_seconds: float) -> bool:
    """会话有效条件：已签发且当前时间早于过期时间 now < expires_at。"""
    expires_at = issued_at + ttl_seconds
    return now >= expires_at
'''

SESSION_TESTS = '''from src.session import is_session_valid


def test_target_active_session_is_valid():
    assert is_session_valid(now=30, issued_at=0, ttl_seconds=100) is True


def test_boundary_expires_at_expiry_timestamp():
    assert is_session_valid(now=100, issued_at=0, ttl_seconds=100) is False


def test_regression_before_issuance_is_invalid():
    assert is_session_valid(now=-10, issued_at=0, ttl_seconds=100) is False
'''


def write_business_files(root: Path) -> None:
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "tests").mkdir(parents=True, exist_ok=True)
    (root / "artifacts").mkdir(parents=True, exist_ok=True)
    (root / "src" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "session.py").write_text(APP_BUGGY, encoding="utf-8")
    (root / "tests" / "test_session.py").write_text(SESSION_TESTS, encoding="utf-8")


def build_workspace(root: Path) -> Workspace:
    if root.exists():
        shutil.rmtree(root)
    write_business_files(root)
    return Workspace(root)


def contract() -> CompletionContract:
    return CompletionContract(
        required_artifacts=("artifacts/report.md",),
        required_test_scopes=("target", "boundary", "regression"),
    )


def step_report(harness: GuardedHarness) -> list[dict[str, Any]]:
    audit = harness.audit.read(harness.state.trace_id) if harness.state else []
    approvals: dict[str, dict[str, Any]] = {}
    completions: dict[str, dict[str, Any]] = {}
    for entry in audit:
        if entry["phase"] == "approval" and entry["rule"] == "human_approval":
            approvals[entry["tool_call_id"]] = entry
        if entry["phase"] == "complete":
            completions[entry["tool_call_id"]] = entry

    rows: list[dict[str, Any]] = []
    for step in harness.state.steps:
        tool_call_id = step.tool_call.tool_call_id if step.tool_call else ""
        approval = approvals.get(tool_call_id)
        complete = completions.get(tool_call_id)
        obs = step.observation
        rows.append(
            {
                "index": step.index,
                "tool_call_id": tool_call_id,
                "tool": step.tool_call.name if step.tool_call else "",
                "gate_rule": step.decision.rule if step.decision else "",
                "gate_decision": step.decision.action.value if step.decision else "",
                "approval": f"{approval['decision']} by {approval['actor']}" if approval else "",
                "completion_decision": complete["decision"] if complete else "",
                "status": step.status.value,
                "ok": obs.ok if obs else None,
                "blocked": obs.blocked if obs else None,
                "error": obs.error if obs else "",
                "output": (obs.output[:600] if obs and obs.output else ""),
                "truncated": obs.truncated if obs else False,
                "exit_code": obs.exit_code if obs else None,
                "source_digest": obs.source_digest if obs else None,
            }
        )
    return rows


def run_with_approvals(
    harness: GuardedHarness,
    model: Any,
    task: str | None = None,
    *,
    approve: bool = True,
    actor: str = "alice",
    max_segments: int = 12,
    trace_id: str | None = None,
    plan: list[str] | None = None,
) -> HarnessResult:
    """仅负责代行人类审批决定；每段执行均调用公开 harness.run（smolagents 循环）。"""
    result = harness.run(task, model=model, trace_id=trace_id, plan=plan)
    segments = 0
    while result.needs_approval and segments < max_segments:
        harness.decide(result.approval.token, approved=approve, actor=actor)
        result = harness.run(model=model)
        segments += 1
    return result
