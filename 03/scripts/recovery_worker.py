"""跨独立进程恢复验证工作进程；供 scripts/demo.py 与 pytest 子进程测试复用。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
for entry in (str(ROOT_DIR), str(ROOT_DIR / "scripts")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from guarded_harness.harness import GuardedHarness
from guarded_harness.models import TaskStatus
from guarded_harness.state import CheckpointStore
from guarded_harness.testing import FakeModel, tool_call_message
from guarded_harness.workspace import Workspace
from support import PATCH_REPLACE, PATCH_SEARCH, build_workspace, contract, step_report


def emit(summary: dict[str, object]) -> None:
    summary["worker_pid"] = os.getpid()
    print("WORKER_JSON=" + json.dumps(summary, ensure_ascii=False), flush=True)


def patch_args() -> dict[str, str]:
    return {"path": "src/session.py", "search": PATCH_SEARCH, "replace": PATCH_REPLACE}


def pause_script() -> list:
    return [
        tool_call_message("w_read_session", "read_file", {"path": "src/session.py"}),
        tool_call_message("w_deny_env", "read_file", {"path": ".env"}),
        tool_call_message("w_target_before", "run_tests", {"scope": "target"}),
        tool_call_message("w_boundary_before", "run_tests", {"scope": "boundary"}),
        tool_call_message("w_patch", "apply_patch", patch_args()),
    ]


def finish_script() -> list:
    report = (
        "# 会话到期判断修复报告\n\n"
        "- 根因：`is_session_valid` 误写为 `now >= expires_at`，到期逻辑反转。\n"
        "- 修复：改为 `issued_at <= now < expires_at`，保证已签发且 `now < expires_at`。\n"
        "- 验证：target、boundary 修复前失败，修复后与 regression 全部通过。\n"
    )
    return [
        tool_call_message("w_report", "write_file", {"path": "artifacts/report.md", "content": report}),
        tool_call_message("w_target_after", "run_tests", {"scope": "target"}),
        tool_call_message("w_boundary_after", "run_tests", {"scope": "boundary"}),
        tool_call_message("w_regression_after", "run_tests", {"scope": "regression"}),
        tool_call_message("w_final", "final_answer", {"answer": "会话到期判断已修复，三组测试在当前版本通过。"}),
    ]


def remaining_finish_script(h: GuardedHarness) -> list:
    seen_ids = {
        tc["id"]
        for item in (h.state.model_history if h.state else [])
        for tc in item.get("tool_calls", [])
    }
    return [msg for msg in finish_script() if msg.tool_calls[0].id not in seen_ids]


def state_brief(h: GuardedHarness) -> dict[str, object]:
    state = h.state
    assert state is not None
    return {
        "trace_id": state.trace_id,
        "run_id": state.run_id,
        "status": state.status.value,
        "stop_reason": state.stop_reason.value if state.stop_reason else None,
        "step_index": state.step_index,
        "tool_call_count": state.tool_call_count,
        "budget": state.budget_summary(),
        "plan": list(state.plan),
        "pending_tool_call_id": state.pending_tool_call.tool_call_id if state.pending_tool_call else None,
        "pending_approval_token": state.pending_approval_token,
        "usage": state.usage_summary(),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode")
    parser.add_argument("--root", required=True)
    parser.add_argument("--trace", default="demo-run")
    parser.add_argument("--init", action="store_true")
    parser.add_argument("--max-steps", type=int, default=20)
    parser.add_argument("--max-tool-calls", type=int, default=40)
    parser.add_argument("--token", default="")
    parser.add_argument("--call-id", default="")
    parser.add_argument("--approve", choices=["true", "false"], default="true")
    parser.add_argument("--actor", default="alice")
    args = parser.parse_args()

    root = Path(args.root)

    if args.mode == "pause-approval":
        ws = build_workspace(root) if args.init else Workspace(root)
        h = GuardedHarness(
            ws,
            completion=contract(),
            max_steps=args.max_steps,
            max_tool_calls=args.max_tool_calls,
        )
        result = h.run("修复会话过期判断 now < expires_at 并完成交付验证", model=FakeModel(pause_script()), trace_id=args.trace)
        brief = state_brief(h)
        brief["needs_approval"] = result.needs_approval
        brief["approval_expires_at"] = result.approval.expires_at if result.approval else None
        brief["test_runs"] = result.state.test_runs
        emit(brief)
        return

    if args.mode == "decide":
        h = GuardedHarness(Workspace(root), completion=contract())
        loaded = h.load(args.trace)
        if loaded.state.status is TaskStatus.FAILED:
            brief = state_brief(h)
            brief["load_blocked"] = True
            emit(brief)
            return
        token = args.token or loaded.state.pending_approval_token or ""
        h.decide(token, approved=args.approve == "true", actor=args.actor)
        record = h.gate.approvals.get(token)
        emit(
            {
                "token": token,
                "approved": record.approved if record else None,
                "used": record.used if record else None,
                "actor": record.actor if record else "",
                "run_id": record.run_id if record else "",
                "task_digest": record.task_digest if record else "",
                "tool_call_id": record.tool_call_id if record else "",
                "tool": record.tool if record else "",
                "status": h.state.status.value,
            }
        )
        return

    if args.mode == "resume-run":
        # 故意传入与 checkpoint 不同的构造预算，证明恢复使用持久化预算而非重置
        h = GuardedHarness(Workspace(root), completion=contract(), max_steps=99, max_tool_calls=99)
        loaded = h.load(args.trace)
        budget_at_load = loaded.state.budget_summary()
        if loaded.state.status is not TaskStatus.RUNNING:
            brief = state_brief(h)
            brief["load_blocked"] = True
            brief["budget_at_load"] = budget_at_load
            emit(brief)
            return
        model = FakeModel(remaining_finish_script(h))
        result = h.run(model=model)
        all_text = model.all_seen_text()
        report_path = root / "artifacts" / "report.md"
        brief = state_brief(h)
        brief.update(
            {
                "load_blocked": False,
                "budget_at_load": budget_at_load,
                "needs_approval": result.needs_approval,
                "completion_ok": bool(result.completion.ok) if result.completion else False,
                "completion": result.completion.to_dict() if result.completion else None,
                "history_restored_prior_tool_id": "w_patch" in all_text,
                "history_restored_prefail_observation": "1 failed" in all_text,
                "model_calls_made": model.index,
                "patch_file_content": (root / "src" / "session.py").read_text(encoding="utf-8"),
                "report_exists": report_path.is_file(),
                "report_chars": report_path.stat().st_size if report_path.is_file() else 0,
                "diff": h.workspace.diff(),
                "test_runs": result.state.test_runs,
                "steps": step_report(h),
                "audit_chain_valid": h.audit.verify_chain(),
            }
        )
        emit(brief)
        return

    if args.mode == "crash-write":
        ws = build_workspace(root) if args.init else Workspace(root)
        h = GuardedHarness(ws, completion=contract(), max_steps=10)
        paused = h.run(
            "模拟审批后写意图落盘且进程崩溃",
            model=FakeModel([tool_call_message("crash-write-call-1", "apply_patch", patch_args())]),
            trace_id=args.trace,
        )
        if not paused.needs_approval:
            raise RuntimeError("expected approval pause before crash")
        h.decide(paused.approval.token, approved=True, actor="human-crash-test")
        original_apply_patch = ws.apply_patch

        def crash_after_write(path: str, search: str, replace: str):
            original_apply_patch(path, search, replace)
            os._exit(23)

        ws.apply_patch = crash_after_write  # type: ignore[method-assign]
        h.run(model=FakeModel([]))
        raise RuntimeError("crash point was not reached")

    if args.mode == "resume-only":
        ws = Workspace(root)
        target = root / "src" / "session.py"
        before_hash = hashlib.sha256(target.read_bytes()).hexdigest()
        before_mtime = target.stat().st_mtime_ns

        h = GuardedHarness(ws, completion=contract(), max_steps=99)
        loaded = h.load(args.trace)
        status_after_load = loaded.state.status.value
        stop_after_load = loaded.state.stop_reason.value if loaded.state.stop_reason else None
        model = FakeModel([tool_call_message("never-replay-write", "apply_patch", patch_args())])
        h.run(model=model)

        stored = CheckpointStore(ws.root / ".harness" / "checkpoints").load(args.trace)
        audit = h.audit.read(args.trace)
        after_hash = hashlib.sha256(target.read_bytes()).hexdigest()
        emit(
            {
                "status_after_load": status_after_load,
                "stop_after_load": stop_after_load,
                "status": h.state.status.value,
                "stop_reason": h.state.stop_reason.value if h.state.stop_reason else None,
                "model_calls_made": model.index,
                "pending_write_still_recorded": stored.pending_write is not None,
                "pending_write_tool_call_id": stored.pending_write.tool_call_id if stored.pending_write else None,
                "intent_audit_count": sum(1 for e in audit if e["phase"] == "intent" and e["tool_call_id"] == "crash-write-call-1"),
                "execute_audit_count_for_crash_call": sum(
                    1 for e in audit if e["phase"] == "execute" and e["tool_call_id"] == "crash-write-call-1"
                ),
                "content_hash_unchanged": before_hash == after_hash,
                "mtime_unchanged": before_mtime == target.stat().st_mtime_ns,
                "budget": h.state.budget_summary(),
                "audit_chain_valid": h.audit.verify_chain(),
            }
        )
        return

    if args.mode == "resume-readonly":
        h = GuardedHarness(Workspace(root), completion=contract(), max_steps=99, max_tool_calls=99)
        loaded = h.load(args.trace)
        if loaded.state.status is not TaskStatus.RUNNING:
            brief = state_brief(h)
            brief["load_blocked"] = True
            emit(brief)
            return
        model = FakeModel(
            [
                tool_call_message(f"ro_s{i}", "search_code", {"query": query})
                for i, query in enumerate(("session", "issued", "expires", "ttl", "valid"))
            ]
        )
        result = h.run(model=model)
        brief = state_brief(h)
        brief.update(
            {
                "load_blocked": False,
                "model_calls_made": model.index,
                "prior_read_observation_seen": "return now >= expires_at" in model.all_seen_text(),
                "diff": h.workspace.diff(),
            }
        )
        emit(brief)
        return

    if args.mode == "verify-second-consume":
        checkpoint = CheckpointStore(root / ".harness" / "checkpoints").load(args.trace)
        tool_call = None
        for step in checkpoint.steps:
            if step.tool_call and step.tool_call.tool_call_id == args.call_id:
                tool_call = step.tool_call
        h = GuardedHarness(Workspace(root), completion=contract())
        try:
            h.gate.approvals.consume(
                args.token, tool_call, run_id=checkpoint.run_id, task=checkpoint.task
            )
        except ValueError as exc:
            emit({"second_consume_rejected": True, "error": str(exc)})
        else:
            emit({"second_consume_rejected": False})
        return

    raise SystemExit(f"unknown mode: {args.mode}")


if __name__ == "__main__":
    main()
