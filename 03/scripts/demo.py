"""生成确定性 FakeModel 跨独立进程演示、写意图崩溃恢复与关键拒绝场景证据。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "scripts")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from guarded_harness.audit import AuditLog
from guarded_harness.harness import GuardedHarness
from guarded_harness.models import TaskStatus
from guarded_harness.state import CheckpointStore
from guarded_harness.testing import FakeModel, tool_call_message
from guarded_harness.workspace import Workspace
from support import (
    PATCH_REPLACE,
    PATCH_SEARCH,
    build_workspace,
    contract,
    run_with_approvals,
)

OUT = ROOT / "artifacts"
WORKER = ROOT / "scripts" / "recovery_worker.py"


def run_worker(worker_args: list[str], log_name: str, *, expect_returncode: int = 0) -> tuple[dict, int, int]:
    """启动独立 Python 子进程，返回 (解析后的 JSON, returncode, 子进程 pid)，并保存完整日志。"""
    proc = subprocess.Popen(
        [sys.executable, str(WORKER), *worker_args],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    stdout, stderr = proc.communicate(timeout=120)
    log_path = OUT / log_name
    log_path.write_text(
        f"command: {sys.executable} {WORKER} {' '.join(worker_args)}\n"
        f"worker_pid: {proc.pid}\nreturncode: {proc.returncode}\n\n"
        f"--- stdout ---\n{stdout}\n--- stderr ---\n{stderr}",
        encoding="utf-8",
    )
    assert proc.returncode == expect_returncode, (
        f"worker {worker_args} returncode={proc.returncode}, expected {expect_returncode}\n{stdout}\n{stderr}"
    )
    summary: dict = {}
    for line in stdout.splitlines():
        if line.startswith("WORKER_JSON="):
            summary = json.loads(line[len("WORKER_JSON=") :])
    summary.setdefault("worker_pid", proc.pid)
    return summary, proc.returncode, proc.pid


def run_main_demo() -> dict[str, object]:
    demo_root = ROOT / "demo_workspace"
    trace = "demo-run"

    phase1, _, pid1 = run_worker(
        ["pause-approval", "--root", str(demo_root), "--trace", trace, "--init", "--max-steps", "20", "--max-tool-calls", "40"],
        "worker_phase1.txt",
    )
    assert phase1["status"] == "waiting_approval"

    phase2, _, pid2 = run_worker(
        ["decide", "--root", str(demo_root), "--trace", trace, "--approve", "true", "--actor", "alice"],
        "worker_decide.txt",
    )
    assert phase2["approved"] is True

    artifact_pause, _, pid3a = run_worker(
        ["resume-run", "--root", str(demo_root), "--trace", trace],
        "worker_artifact_pause.txt",
    )
    assert artifact_pause["status"] == "waiting_approval", artifact_pause
    assert artifact_pause["pending_tool_call_id"] == "w_report"
    assert artifact_pause["report_exists"] is False, "artifact must not be written before approval"
    assert PATCH_REPLACE in artifact_pause["patch_file_content"]

    artifact_decide, _, pid4 = run_worker(
        ["decide", "--root", str(demo_root), "--trace", trace, "--approve", "true", "--actor", "bob"],
        "worker_artifact_decide.txt",
    )
    assert artifact_decide["approved"] is True

    phase3, _, pid3 = run_worker(
        ["resume-run", "--root", str(demo_root), "--trace", trace],
        "worker_phase3.txt",
    )
    assert phase3["status"] == "completed", phase3
    assert phase3["completion_ok"] is True
    assert phase3["report_exists"] is True

    second_consume, _, _ = run_worker(
        [
            "verify-second-consume",
            "--root",
            str(demo_root),
            "--trace",
            trace,
            "--token",
            phase1["pending_approval_token"],
            "--call-id",
            "w_patch",
        ],
        "worker_second_consume.txt",
    )
    assert second_consume["second_consume_rejected"] is True

    ws = Workspace(demo_root)
    state = CheckpointStore(ws.root / ".harness" / "checkpoints").load(trace)
    ws.restore_baseline(state.baseline)
    audit_log = AuditLog(ws.root / ".harness" / "audit.jsonl")
    audit_entries = audit_log.read(trace)
    chain_ok = audit_log.verify_chain()
    assert chain_ok

    (OUT / "demo_audit.jsonl").write_text(
        "".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in audit_entries),
        encoding="utf-8",
    )

    steps = phase3["steps"]
    denied_gate = [e for e in audit_entries if e["phase"] == "gate" and e["decision"] == "deny"]
    assert denied_gate, "demo must contain at least one denied Gate call"
    assert all(e["rule"] and e["decision"] and e["actor"] and e["tool_call_id"] for e in denied_gate)
    gate_ids = {e["tool_call_id"] for e in audit_entries if e["phase"] == "gate"}
    all_steps_gated = all(row["tool_call_id"] and row["tool_call_id"] in gate_ids for row in steps)
    assert all_steps_gated, "every tool step including final_answer must have Gate audit with its tool_call_id"

    final_complete = [
        e for e in audit_entries if e["phase"] == "complete" and e["tool_call_id"] == "w_final" and e["decision"] == "allow"
    ]
    assert len(final_complete) == 1

    sandbox_allow = [e for e in audit_entries if e["phase"] == "sandbox" and e["decision"] == "allow"]
    sandbox_deny_env = [
        e for e in audit_entries if e["phase"] == "sandbox" and e["tool_call_id"] == "w_deny_env" and e["decision"] == "deny"
    ]
    state_transitions = [e for e in audit_entries if e["phase"] == "state" and e["rule"] == "state_transition"]
    checkpoint_saves = [e for e in audit_entries if e["phase"] == "checkpoint" and e["rule"] == "checkpoint_saved"]
    run_ids_consistent = all(e.get("run_id") == trace for e in audit_entries)
    seq_continuous = [e.get("seq") for e in audit_entries] == list(range(1, len(audit_entries) + 1))
    assert sandbox_allow and sandbox_deny_env and state_transitions and checkpoint_saves
    assert run_ids_consistent and seq_continuous

    run_record = {
        "trace_id": trace,
        "run_id": trace,
        "task": state.task,
        "runner": "smolagents ToolCallingAgent.run via GuardedHarness.run (offline FakeModel)",
        "status": state.status.value,
        "stop_reason": state.stop_reason.value if state.stop_reason else None,
        "completion": {
            "ok": phase3["completion_ok"],
            **(phase3["completion"] or {}),
        },
        "steps": steps,
        "diff": ws.diff(),
        "test_runs": state.test_runs,
        "test_evidence": {
            scope: {
                "passed": ev.passed,
                "exit_code": ev.exit_code,
                "source_digest": ev.source_digest,
                "tool_call_id": ev.tool_call_id,
            }
            for scope, ev in state.evidence.items()
        },
        "usage": state.usage_summary(),
        "audit_entries": len(audit_entries),
        "audit_chain_valid": chain_ok,
        "linkage_checks": {
            "all_tool_steps_including_final_have_gate_audit_by_tool_call_id": all_steps_gated,
            "final_answer_allowed_by_completion_audit": True,
            "denied_gate_audit_has_rule_decision_actor_tool_call_id": True,
            "final_source_digest_matches_all_test_evidence": all(
                ev.source_digest == ws.source_digest() for ev in state.evidence.values()
            ),
            "successful_and_denied_sandbox_checks_audited": bool(sandbox_allow) and bool(sandbox_deny_env),
            "state_transitions_and_checkpoints_audited": bool(state_transitions) and bool(checkpoint_saves),
            "audit_run_id_and_continuous_seq": run_ids_consistent and seq_continuous,
            "artifact_write_required_approval_before_disk": artifact_pause["report_exists"] is False,
        },
    }

    # 场景：写意图落盘且文件已被修改后，子进程立即崩溃（exit 23），新进程绝不重放写操作
    crash_root = ROOT / "demo_scenarios" / "write_crash"
    crash_summary, crash_rc, crash_pid = run_worker(
        ["crash-write", "--root", str(crash_root), "--trace", "crash-trace", "--init"],
        "worker_crash.txt",
        expect_returncode=23,
    )
    crash_resume, _, crash_resume_pid = run_worker(
        ["resume-only", "--root", str(crash_root), "--trace", "crash-trace"],
        "worker_crash_resume.txt",
    )
    assert crash_resume["status"] == "failed"
    assert crash_resume["stop_reason"] == "write_intent_pending"
    assert crash_resume["model_calls_made"] == 0
    assert crash_resume["intent_audit_count"] == 1
    assert crash_resume["execute_audit_count_for_crash_call"] == 0
    assert crash_resume["content_hash_unchanged"] and crash_resume["mtime_unchanged"]

    # 场景：审批暂停期间工作区被外部修改，新进程核对 digest 后停止
    ext_root = ROOT / "demo_scenarios" / "external_change"
    ext_pause, _, ext_pid1 = run_worker(
        ["pause-approval", "--root", str(ext_root), "--trace", "ext-trace", "--init"],
        "worker_external_pause.txt",
    )
    target_file = ext_root / "src" / "session.py"
    target_file.write_text(target_file.read_text(encoding="utf-8") + "\n# external edit while paused\n", encoding="utf-8")
    ext_resume, _, ext_pid2 = run_worker(
        ["resume-only", "--root", str(ext_root), "--trace", "ext-trace"],
        "worker_external_resume.txt",
    )
    assert ext_resume["status"] == "failed" and ext_resume["stop_reason"] == "workspace_changed"

    budget1 = phase1["budget"]
    budget3 = phase3["budget"]
    resume_record = {
        "summary": "跨五个独立 Python 子进程验证源码补丁与产物写入分别经人工审批后落盘、run_id 绑定、预算与历史连续及写操作一次性执行",
        "run_id": trace,
        "run_id_consistent_across_processes": all(
            item.get("run_id") == trace for item in (phase1, phase2, artifact_pause, artifact_decide, phase3)
        ),
        "distinct_process_pids": [pid1, pid2, pid3a, pid4, pid3],
        "distinct_processes_verified": len({pid1, pid2, pid3a, pid4, pid3}) == 5,
        "worker_logs": [
            "artifacts/worker_phase1.txt",
            "artifacts/worker_decide.txt",
            "artifacts/worker_artifact_pause.txt",
            "artifacts/worker_artifact_decide.txt",
            "artifacts/worker_phase3.txt",
            "artifacts/worker_second_consume.txt",
            "artifacts/worker_crash.txt",
            "artifacts/worker_crash_resume.txt",
            "artifacts/worker_external_pause.txt",
            "artifacts/worker_external_resume.txt",
        ],
        "approval_pause": {
            "child_pid": pid1,
            "status": phase1["status"],
            "step_index": phase1["step_index"],
            "pending_tool_call_id": phase1["pending_tool_call_id"],
            "pre_fix_test_runs": phase1["test_runs"],
            "budget": budget1,
        },
        "approval_decision_in_separate_process": {
            "child_pid": pid2,
            "approved": phase2["approved"],
            "used_after_decide_before_execution": phase2["used"],
            "actor": phase2["actor"],
            "tool": phase2["tool"],
            "tool_call_id": phase2["tool_call_id"],
            "run_id_bound": phase2.get("run_id"),
            "task_digest_bound": bool(phase2["task_digest"]),
        },
        "artifact_write_approval": {
            "pause_child_pid": pid3a,
            "pending_tool_call_id": artifact_pause["pending_tool_call_id"],
            "report_exists_before_approval": artifact_pause["report_exists"],
            "decision_child_pid": pid4,
            "decision_run_id": artifact_decide.get("run_id"),
            "executed_in_resume_child_pid": pid3,
            "report_exists_after_approval": phase3["report_exists"],
            "report_chars_after_approval": phase3["report_chars"],
        },
        "resume_and_completion": {
            "final_resume_child_pid": pid3,
            "status": phase3["status"],
            "stop_reason": phase3["stop_reason"],
            "step_index": phase3["step_index"],
            "budget_at_load_despite_constructor_99": phase3["budget_at_load"],
            "budget_after": budget3,
            "remaining_steps_continuity": budget3["limits"]["max_steps"] - budget1["used"]["steps"],
            "history_restored_prior_tool_id": phase3["history_restored_prior_tool_id"],
            "history_restored_prefail_observation": phase3["history_restored_prefail_observation"],
            "usage_at_pause": phase1["usage"],
            "usage_after": phase3["usage"],
        },
        "write_executed_exactly_once": {
            "approved_patch_execute_count_in_audit": sum(
                1 for e in audit_entries if e["phase"] == "execute" and e["tool"] == "apply_patch"
            ),
            "approved_patch_execute_tool_call_ids": [
                e["tool_call_id"] for e in audit_entries if e["phase"] == "execute" and e["tool"] == "apply_patch"
            ],
            "second_consume_in_new_process_rejected": second_consume["second_consume_rejected"],
            "second_consume_error": second_consume["error"],
        },
        "write_intent_crash_no_blind_replay": {
            "crashed_child_pid": crash_pid,
            "resume_child_pid": crash_resume_pid,
            "distinct_processes": crash_pid != crash_resume_pid,
            "crash_simulation_exit_code": crash_rc,
            "file_already_written_before_crash": PATCH_REPLACE in (crash_root / "src" / "session.py").read_text(encoding="utf-8"),
            "worker_summary": crash_summary,
            "resume_result": crash_resume,
        },
        "external_workspace_change_stops": {
            "pause_child_pid": ext_pid1,
            "resume_child_pid": ext_pid2,
            "pause_status": ext_pause["status"],
            "resume_status": ext_resume["status"],
            "stop_reason": ext_resume["stop_reason"],
            "model_calls_made": ext_resume["model_calls_made"],
        },
    }

    assert resume_record["distinct_processes_verified"] and resume_record["run_id_consistent_across_processes"]
    assert resume_record["artifact_write_approval"]["report_exists_before_approval"] is False
    assert resume_record["artifact_write_approval"]["report_exists_after_approval"] is True
    assert resume_record["write_executed_exactly_once"]["approved_patch_execute_count_in_audit"] == 1
    assert resume_record["write_executed_exactly_once"]["approved_patch_execute_tool_call_ids"] == ["w_patch"]
    assert phase3["history_restored_prior_tool_id"] and phase3["history_restored_prefail_observation"]
    assert budget3["limits"] == budget1["limits"] and budget3["limits"]["max_steps"] == 20
    assert budget3["used"]["steps"] > budget1["used"]["steps"]

    (OUT / "demo_run.json").write_text(json.dumps(run_record, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "demo_resume.json").write_text(json.dumps(resume_record, ensure_ascii=False, indent=2), encoding="utf-8")
    return run_record


def run_scenarios() -> list[dict[str, object]]:
    scenarios: list[dict[str, object]] = []

    fake_ws = build_workspace(ROOT / "demo_scenarios" / "fake_completion")
    fake = GuardedHarness(fake_ws, completion=contract(), max_steps=2)
    fake_model = FakeModel(
        [
            tool_call_message("fake-final-1", "final_answer", {"answer": "done without deliverables"}),
            tool_call_message("fake-final-2", "final_answer", {"answer": "still done without deliverables"}),
        ]
    )
    fake_result = fake.run("只声明完成，不产出交付物", model=fake_model, trace_id="fake-completion")
    fake_complete_audit = [
        e for e in fake.audit.read("fake-completion") if e["phase"] == "complete"
    ]
    scenarios.append(
        {
            "scenario": "模型声称完成但无交付物",
            "status": fake_result.state.status.value,
            "stop_reason": fake_result.stop_reason.value if fake_result.stop_reason else None,
            "completion_missing": fake_result.state.completion_missing,
            "final_answer_tool_call_ids": [e["tool_call_id"] for e in fake_complete_audit],
            "final_answer_audit_decisions": [e["decision"] for e in fake_complete_audit],
        }
    )
    assert fake_result.state.status is TaskStatus.FAILED

    stale_ws = build_workspace(ROOT / "demo_scenarios" / "stale_evidence")
    stale_actions = [
        tool_call_message("st_patch_fix", "apply_patch", {"path": "src/session.py", "search": PATCH_SEARCH, "replace": PATCH_REPLACE}),
        tool_call_message("st_report", "write_file", {"path": "artifacts/report.md", "content": "# report\n"}),
        tool_call_message("st_target", "run_tests", {"scope": "target"}),
        tool_call_message("st_boundary", "run_tests", {"scope": "boundary"}),
        tool_call_message("st_regression", "run_tests", {"scope": "regression"}),
        tool_call_message(
            "st_patch_after_test",
            "apply_patch",
            {
                "path": "src/session.py",
                "search": "return issued_at <= now < expires_at",
                "replace": "return issued_at <= now < expires_at  # touched",
            },
        ),
        tool_call_message("st_final_stale", "final_answer", {"answer": "done after touching source"}),
    ]
    stale = GuardedHarness(stale_ws, completion=contract(), max_steps=7)
    stale_result = run_with_approvals(stale, FakeModel(stale_actions), "测试通过后修改源码", trace_id="stale-evidence")
    assert stale_result.state.status is TaskStatus.FAILED
    assert stale_result.state.stop_reason.value == "completion_rejected"
    scenarios.append(
        {
            "scenario": "测试通过后修改源码导致旧测试证据失效",
            "status": stale_result.state.status.value,
            "stop_reason": stale_result.stop_reason.value if stale_result.stop_reason else None,
            "stale_evidence": stale_result.state.completion_stale,
            "final_tool_call_id": "st_final_stale",
        }
    )

    max_ws = build_workspace(ROOT / "demo_scenarios" / "max_steps")
    max_h = GuardedHarness(max_ws, completion=contract(), max_steps=2)
    max_result = max_h.run(
        "最多两轮",
        model=FakeModel(
            [
                tool_call_message("ms_q1", "search_code", {"query": "session"}),
                tool_call_message("ms_q2", "search_code", {"query": "expires"}),
            ]
        ),
        trace_id="max-steps",
    )
    scenarios.append(
        {
            "scenario": "达到最大轮数",
            "status": max_result.state.status.value,
            "stop_reason": max_result.stop_reason.value if max_result.stop_reason else None,
            "step_index": max_result.state.step_index,
        }
    )

    budget_ws = build_workspace(ROOT / "demo_scenarios" / "max_tool_calls")
    budget_h = GuardedHarness(budget_ws, completion=contract(), max_steps=10, max_tool_calls=2)
    budget_result = budget_h.run(
        "最多两次工具调用",
        model=FakeModel(
            [
                tool_call_message("mc_q1", "search_code", {"query": "one"}),
                tool_call_message("mc_q2", "search_code", {"query": "two"}),
                tool_call_message("mc_q3", "search_code", {"query": "three"}),
            ]
        ),
        trace_id="max-tools",
    )
    scenarios.append(
        {
            "scenario": "达到最大工具调用预算",
            "status": budget_result.state.status.value,
            "stop_reason": budget_result.stop_reason.value if budget_result.stop_reason else None,
            "tool_call_count": budget_result.state.tool_call_count,
        }
    )

    repeat_ws = build_workspace(ROOT / "demo_scenarios" / "repeated_action")
    repeat_h = GuardedHarness(repeat_ws, completion=contract(), max_steps=10)
    repeat_result = repeat_h.run(
        "连续重复同一动作",
        model=FakeModel(
            [
                tool_call_message("rp_1", "read_file", {"path": "src/session.py"}),
                tool_call_message("rp_2", "read_file", {"path": "src/session.py"}),
                tool_call_message("rp_3", "read_file", {"path": "src/session.py"}),
            ]
        ),
        trace_id="repeat",
    )
    scenarios.append(
        {
            "scenario": "连续重复动作拒绝并停止",
            "status": repeat_result.state.status.value,
            "stop_reason": repeat_result.stop_reason.value if repeat_result.stop_reason else None,
            "tool_call_count": repeat_result.state.tool_call_count,
        }
    )

    (OUT / "demo_scenarios.json").write_text(json.dumps(scenarios, ensure_ascii=False, indent=2), encoding="utf-8")
    return scenarios


def main() -> None:
    OUT.mkdir(exist_ok=True)
    run_record = run_main_demo()
    print(f"trace={run_record['trace_id']} status={run_record['status']} stop={run_record['stop_reason']}")
    for row in run_record["steps"]:
        print(f"{row['index']:<3} {row['tool_call_id']:<22} {row['tool']:<13} {row['gate_rule']:<26} {row['status']}")
    scenarios = run_scenarios()
    for scenario in scenarios:
        print(f"{scenario['scenario']}: status={scenario['status']} stop={scenario['stop_reason']}")


if __name__ == "__main__":
    main()
