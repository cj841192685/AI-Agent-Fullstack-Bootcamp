import threading

import pytest
from smolagents.agents import MultiStepAgent
from smolagents.models import ChatMessage, ChatMessageToolCall, ChatMessageToolCallFunction, MessageRole

from guarded_harness import FakeModel, GuardedHarness, Workspace, tool_call_message
from guarded_harness.models import StopReason, TaskStatus
from support import PATCH_REPLACE, PATCH_SEARCH, contract, run_with_approvals, write_business_files


def patch_call(call_id="c-patch"):
    return tool_call_message(
        call_id,
        "apply_patch",
        {"path": "src/session.py", "search": PATCH_SEARCH, "replace": PATCH_REPLACE},
    )


def report_call(call_id="c-report"):
    return tool_call_message(
        call_id,
        "write_file",
        {"path": "artifacts/report.md", "content": "# 会话修复报告\n修复 issued_at <= now < expires_at。\n", "overwrite": True},
    )


def test_public_run_calls_real_toolcalling_agent_loop(monkeypatch, business):
    original_run = MultiStepAgent.run
    calls = []

    def spy_run(self, *args, **kwargs):
        calls.append((type(self).__name__, args, kwargs))
        return original_run(self, *args, **kwargs)

    monkeypatch.setattr(MultiStepAgent, "run", spy_run)
    script = [
        tool_call_message("r1", "read_file", {"path": "src/session.py"}),
        tool_call_message("f1", "final_answer", {"answer": "nothing delivered"}),
    ]
    h = GuardedHarness(business, completion=contract(), max_steps=2)
    result = h.run("public entry must run smolagents", model=FakeModel(script))

    assert calls and all(name == "GuardedToolCallingAgent" for name, _, _ in calls)
    assert all(isinstance(kwargs.get("max_steps"), int) for _, _, kwargs in calls)
    assert result.state.status is TaskStatus.FAILED
    assert result.stop_reason is StopReason.COMPLETION_REJECTED


def test_full_business_repair_pauses_for_approval_and_completes_with_fresh_tests(business):
    script = [
        tool_call_message("c_read_src", "read_file", {"path": "src/session.py"}),
        tool_call_message("c_read_tests", "read_file", {"path": "tests/test_session.py"}),
        tool_call_message("c_pre_target", "run_tests", {"scope": "target"}),
        tool_call_message("c_pre_boundary", "run_tests", {"scope": "boundary"}),
        patch_call("c_patch_original"),
        report_call("c_report"),
        tool_call_message("c_t_after", "run_tests", {"scope": "target"}),
        tool_call_message("c_b_after", "run_tests", {"scope": "boundary"}),
        tool_call_message("c_r_after", "run_tests", {"scope": "regression"}),
        tool_call_message("c_final", "final_answer", {"answer": "修复完成，三组测试通过"}),
    ]
    model = FakeModel(script)
    h = GuardedHarness(business, completion=contract(), max_steps=20, max_tool_calls=30)
    paused = h.run("修复会话有效期", model=model, trace_id="happy")

    assert paused.needs_approval and paused.state.status is TaskStatus.WAITING_APPROVAL
    assert "return now >= expires_at" in (business.root / "src" / "session.py").read_text(encoding="utf-8")

    h.decide(paused.approval.token, approved=True, actor="alice")
    assert h.state.status is TaskStatus.RUNNING
    assert "return now >= expires_at" in (business.root / "src" / "session.py").read_text(encoding="utf-8"), (
        "decide only records decision; write executes once in next run()"
    )

    after_patch = h.run(model=model)
    assert after_patch.needs_approval and after_patch.state.status is TaskStatus.WAITING_APPROVAL
    assert after_patch.approval.tool_call_id == "c_report"
    assert PATCH_REPLACE in (business.root / "src" / "session.py").read_text(encoding="utf-8")
    report_file = business.root / "artifacts" / "report.md"
    assert not report_file.exists(), "artifact write must not touch disk before human approval"

    h.decide(after_patch.approval.token, approved=True, actor="bob")
    assert not report_file.exists(), "decide only records decision; report lands on next run()"
    result = h.run(model=model)
    assert result.state.status is TaskStatus.COMPLETED and result.stop_reason is StopReason.COMPLETED
    assert result.completion is not None and result.completion.ok
    assert report_file.is_file() and "修复" in report_file.read_text(encoding="utf-8")
    assert PATCH_REPLACE in (business.root / "src" / "session.py").read_text(encoding="utf-8")
    assert "-    return now >= expires_at" in business.diff()

    pre_failed = [r for r in result.state.test_runs if not r["passed"]]
    assert {r["scope"] for r in pre_failed} == {"target", "boundary"}
    assert all(r["exit_code"] == 1 and r["source_digest"] != business.source_digest() for r in pre_failed)
    assert all(ev.passed and ev.source_digest == business.source_digest() for ev in result.state.evidence.values())

    audit = h.audit.read("happy")
    gate_ids = {e["tool_call_id"] for e in audit if e["phase"] == "gate"}
    for step in result.state.steps:
        assert step.tool_call.tool_call_id in gate_ids
    complete = [e for e in audit if e["phase"] == "complete"]
    assert len(complete) == 1 and complete[0]["tool_call_id"] == "c_final" and complete[0]["decision"] == "allow"


def test_denied_and_rejected_final_then_model_recovers_to_complete(business):
    script = [
        tool_call_message("d_escape", "read_file", {"path": "../outside"}),
        tool_call_message("d_schema", "write_file", {"content": "no path"}),
        tool_call_message("d_cmd", "run_command", {"command": ["sh", "-c", "echo bad"]}),
        tool_call_message("f_early", "final_answer", {"answer": "done too early"}),
        patch_call("c_patch_ok"),
        report_call("c_report_ok"),
        tool_call_message("t1", "run_tests", {"scope": "target"}),
        tool_call_message("t2", "run_tests", {"scope": "boundary"}),
        tool_call_message("t3", "run_tests", {"scope": "regression"}),
        tool_call_message("f_ok", "final_answer", {"answer": "done after fixing evidence"}),
    ]
    h = GuardedHarness(business, completion=contract(), max_steps=25)
    result = run_with_approvals(h, FakeModel(script), "拒绝后仍能修复并完成", trace_id="recover")

    assert result.state.status is TaskStatus.COMPLETED
    gate_denials = {
        e["tool_call_id"]: e["rule"]
        for e in h.audit.read("recover")
        if e["phase"] == "gate" and e["decision"] == "deny"
    }
    assert gate_denials["d_escape"] == "path_escape"
    assert gate_denials["d_schema"] == "schema_required"
    assert gate_denials["d_cmd"] == "command_not_allowed"
    completes = [e for e in h.audit.read("recover") if e["phase"] == "complete"]
    assert [(e["tool_call_id"], e["decision"]) for e in completes] == [("f_early", "deny"), ("f_ok", "allow")]


def test_stale_evidence_rejected_then_rerun_current_source_allows_completion(business):
    script = [
        patch_call("p_first"),
        report_call("rep_1"),
        tool_call_message("old_t", "run_tests", {"scope": "target"}),
        tool_call_message("old_b", "run_tests", {"scope": "boundary"}),
        tool_call_message("old_r", "run_tests", {"scope": "regression"}),
        tool_call_message(
            "p_after_test",
            "apply_patch",
            {
                "path": "src/session.py",
                "search": "return issued_at <= now < expires_at",
                "replace": "return issued_at <= now < expires_at  # v2",
            },
        ),
        tool_call_message("fin_stale", "final_answer", {"answer": "reuse old test evidence"}),
        tool_call_message("new_t", "run_tests", {"scope": "target"}),
        tool_call_message("new_b", "run_tests", {"scope": "boundary"}),
        tool_call_message("new_r", "run_tests", {"scope": "regression"}),
        tool_call_message("fin_fresh", "final_answer", {"answer": "reran tests on current source"}),
    ]
    h = GuardedHarness(business, completion=contract(), max_steps=30)
    result = run_with_approvals(h, FakeModel(script), "旧证据失效后重跑", trace_id="stale-then-rerun")

    assert result.state.status is TaskStatus.COMPLETED and result.completion.ok
    completes = [e for e in h.audit.read("stale-then-rerun") if e["phase"] == "complete"]
    assert [(e["tool_call_id"], e["decision"]) for e in completes] == [
        ("fin_stale", "deny"),
        ("fin_fresh", "allow"),
    ]
    assert completes[0]["stale_evidence"], "first rejection must cite stale test evidence"
    stale_test_ids = [e["tool_call_id"] for e in h.audit.read("stale-then-rerun") if e["phase"] == "execute" and e.get("passed")]
    assert set(stale_test_ids) == {"old_t", "old_b", "old_r", "new_t", "new_b", "new_r"}


def test_budget_limits_stop_with_explicit_reasons(business):
    max_steps_h = GuardedHarness(business, max_steps=2)
    ms = max_steps_h.run(
        "max steps",
        model=FakeModel(
            [
                tool_call_message("s1", "search_code", {"query": "aaa"}),
                tool_call_message("s2", "search_code", {"query": "bbb"}),
                tool_call_message("s3", "search_code", {"query": "ccc"}),
            ]
        ),
        trace_id="ms",
    )
    assert ms.state.status is TaskStatus.FAILED and ms.stop_reason is StopReason.MAX_STEPS
    assert ms.state.step_index == 2

    tool_h = GuardedHarness(business, max_steps=10, max_tool_calls=2)
    mc = tool_h.run(
        "max tools",
        model=FakeModel(
            [
                tool_call_message("t1", "search_code", {"query": "a"}),
                tool_call_message("t2", "search_code", {"query": "b"}),
                tool_call_message("t3", "search_code", {"query": "c"}),
            ]
        ),
        trace_id="mc",
    )
    assert mc.stop_reason is StopReason.MAX_TOOL_CALLS and mc.state.tool_call_count == 2

    token_model = FakeModel(
        [
            tool_call_message("k1", "search_code", {"query": "x"}, input_tokens=40, output_tokens=20),
            tool_call_message("k2", "search_code", {"query": "y"}, input_tokens=40, output_tokens=20),
            tool_call_message("k3", "search_code", {"query": "z"}, input_tokens=40, output_tokens=20),
        ]
    )
    token_h = GuardedHarness(business, max_steps=10, max_tokens=100)
    mt = token_h.run("max tokens", model=token_model, trace_id="mt")
    assert mt.stop_reason is StopReason.MAX_TOKEN_BUDGET
    assert token_model.index == 2, "token budget must stop before a third model generation"

    time_h = GuardedHarness(business, max_steps=10, max_time_seconds=0.05)
    mtb = time_h.run(
        "max time",
        model=FakeModel([tool_call_message("slow1", "run_tests", {"scope": "target"})], repeat_last=True),
        trace_id="mtime",
    )
    assert mtb.stop_reason is StopReason.MAX_TIME_BUDGET and mtb.state.status is TaskStatus.FAILED


def test_repeated_consecutive_action_stops_before_third_execution(business):
    script = [tool_call_message(f"rep{i}", "read_file", {"path": "src/session.py"}) for i in range(5)]
    h = GuardedHarness(business, max_steps=10, repeat_threshold=3)
    result = h.run("repeat loop", model=FakeModel(script), trace_id="repeat")
    assert result.state.status is TaskStatus.FAILED and result.stop_reason is StopReason.REPEATED_ACTION
    read_exec = [e for e in h.audit.read("repeat") if e["phase"] == "execute" and e["tool"] == "read_file"]
    assert len(read_exec) == 2, "third identical call must be denied before execution"
    repeat_deny = [e for e in h.audit.read("repeat") if e["phase"] == "gate" and e["rule"] == "repeated_action"]
    assert len(repeat_deny) == 1 and repeat_deny[0]["tool_call_id"] == "rep2"


def test_rejected_human_approval_does_not_execute_and_new_call_can_approve(business):
    script = [
        patch_call("p_rejected"),
        patch_call("p_new_approved"),
        report_call("rep_ok"),
        tool_call_message("tt", "run_tests", {"scope": "target"}),
        tool_call_message("bb", "run_tests", {"scope": "boundary"}),
        tool_call_message("rr", "run_tests", {"scope": "regression"}),
        tool_call_message("ff", "final_answer", {"answer": "completed after new approval"}),
    ]
    model = FakeModel(script)
    h1 = GuardedHarness(business, completion=contract(), max_steps=20)
    paused = h1.run("first approval rejected", model=model, trace_id="rej-app")
    assert paused.needs_approval

    h2 = GuardedHarness(Workspace(business.root), completion=contract())
    loaded = h2.load("rej-app")
    assert loaded.state.status is TaskStatus.WAITING_APPROVAL
    h2.decide(paused.approval.token, approved=False, actor="reviewer")
    assert "return now >= expires_at" in (business.root / "src" / "session.py").read_text(encoding="utf-8")

    # 全新进程式实例只凭 checkpoint 与持久化审批记录续跑
    h3 = GuardedHarness(Workspace(business.root), completion=contract())
    h3.load("rej-app")
    result = run_with_approvals(h3, model)
    assert result.state.status is TaskStatus.COMPLETED
    assert result.state.tool_call_count > loaded.state.tool_call_count


def test_cancel_event_stops_without_calling_model(business):
    cancel = threading.Event()
    cancel.set()
    model = FakeModel([patch_call("never")])
    h = GuardedHarness(business, cancel_event=cancel, max_steps=5)
    result = h.run("cancelled run", model=model)
    assert result.state.status is TaskStatus.FAILED and result.stop_reason is StopReason.CANCELLED
    assert model.index == 0


def test_mixed_final_answer_batch_is_rejected(business):
    mixed = ChatMessage(
        role=MessageRole.ASSISTANT,
        tool_calls=[
            ChatMessageToolCall(
                function=ChatMessageToolCallFunction(name="read_file", arguments={"path": "src/session.py"}),
                id="mix-read-id",
                type="function",
            ),
            ChatMessageToolCall(
                function=ChatMessageToolCallFunction(name="final_answer", arguments={"answer": "done"}),
                id="mix-final-id",
                type="function",
            ),
        ],
    )
    h = GuardedHarness(business, max_steps=1)
    result = h.run("mixed batch", model=FakeModel([mixed]), trace_id="mix")

    assert result.state.status is TaskStatus.FAILED
    gate_rules = {(e["tool_call_id"], e["rule"]) for e in h.audit.read("mix") if e["phase"] == "gate"}
    assert ("mix-final-id", "final_answer_batch") in gate_rules
    assert ("mix-read-id", "read_only") in gate_rules


def test_code_understanding_completes_via_fake_model_with_grounded_artifact(business):
    from guarded_harness.completion import CompletionContract

    vague_text = "# 代码理解\n代码没有问题。\n"
    grounded_text = (
        "# 会话有效期代码理解\n"
        "`src/session.py` 中 `is_session_valid` 计算 `expires_at = issued_at + ttl_seconds`，"
        "当前函数体最后一行为 `return now >= expires_at`，与 `now < expires_at` 的有效期语义相反。\n"
        "`tests/test_session.py` 含 `test_target_active_session_is_valid` 等边界断言。\n"
    )
    script = [
        tool_call_message("u_read_src", "read_file", {"path": "src/session.py"}),
        tool_call_message("u_read_tests", "read_file", {"path": "tests/test_session.py"}),
        tool_call_message("u_test_reg", "run_tests", {"scope": "regression"}),
        tool_call_message("u_vague", "write_file", {"path": "artifacts/code-understanding.md", "content": vague_text}),
        tool_call_message("u_final_vague", "final_answer", {"answer": "已理解代码"}),
        tool_call_message(
            "u_grounded",
            "write_file",
            {"path": "artifacts/code-understanding.md", "content": grounded_text, "overwrite": True},
        ),
        tool_call_message("u_final_ok", "final_answer", {"answer": "已完成代码理解并给出源码依据"}),
    ]
    model = FakeModel(script)
    artifact_file = business.root / "artifacts" / "code-understanding.md"
    contract = CompletionContract(
        required_artifacts=("artifacts/code-understanding.md",),
        required_test_scopes=("regression",),
        require_source_change=False,
        forbid_test_changes=True,
        artifact_terms=("is_session_valid", "expires_at"),
    )
    h = GuardedHarness(business, completion=contract, max_steps=20, max_tool_calls=30)

    snapshots: list[tuple[str, bool, str]] = []
    result = h.run("阅读源码生成代码理解说明", model=model, trace_id="code-understanding")
    while result.needs_approval and len(snapshots) < 5:
        call = result.state.pending_tool_call
        assert call is not None and call.name == "write_file"
        before_exists = artifact_file.exists()
        before_text = artifact_file.read_text(encoding="utf-8") if before_exists else ""
        snapshots.append((call.tool_call_id, before_exists, before_text))
        h.decide(result.approval.token, approved=True, actor="reviewer")
        result = h.run(model=model)

    assert result.state.status is TaskStatus.COMPLETED and result.stop_reason is StopReason.COMPLETED
    assert result.completion is not None and result.completion.ok
    assert len(snapshots) == 2, "both artifact creation and overwrite must pause for approval"
    assert snapshots[0] == ("u_vague", False, ""), "first artifact not on disk before approval"
    assert snapshots[1] == ("u_grounded", True, vague_text), "overwrite must not land before approval"
    assert artifact_file.read_text(encoding="utf-8") == grounded_text

    completes = [e for e in h.audit.read("code-understanding") if e["phase"] == "complete"]
    assert [(e["tool_call_id"], e["decision"]) for e in completes] == [
        ("u_final_vague", "deny"),
        ("u_final_ok", "allow"),
    ]
    assert any("lacks source-grounded term" in item for item in completes[0]["missing"])
    assert "return now >= expires_at" in model.all_seen_text(), "model received real source text"
    assert business.changed_paths() == ["artifacts/code-understanding.md"]


def test_full_run_audit_links_sandbox_state_and_checkpoints_in_order(business):
    script = [
        tool_call_message("a_deny_env", "read_file", {"path": ".env"}),
        tool_call_message("a_read", "read_file", {"path": "src/session.py"}),
        patch_call("a_patch"),
        report_call("a_report"),
        tool_call_message("a_t", "run_tests", {"scope": "target"}),
        tool_call_message("a_b", "run_tests", {"scope": "boundary"}),
        tool_call_message("a_r", "run_tests", {"scope": "regression"}),
        tool_call_message("a_final", "final_answer", {"answer": "审计全链路核对完成"}),
    ]
    h = GuardedHarness(business, completion=contract(), max_steps=20)
    result = run_with_approvals(h, FakeModel(script), "审计全链路核对", trace_id="audit-full")
    assert result.state.status is TaskStatus.COMPLETED

    entries = h.audit.read("audit-full")
    assert h.audit.verify_chain() is True
    assert [e["seq"] for e in entries] == list(range(1, len(entries) + 1))
    assert all(e["run_id"] == "audit-full" and e["trace_id"] == "audit-full" for e in entries)

    env_sandbox = [e for e in entries if e["phase"] == "sandbox" and e["tool_call_id"] == "a_deny_env"]
    assert env_sandbox and env_sandbox[0]["decision"] == "deny" and env_sandbox[0]["rule"] == "protected_path"

    patch_seq = [e for e in entries if e["tool_call_id"] == "a_patch"]
    patch_rules = [(e["phase"], e["rule"], e["decision"]) for e in patch_seq]
    expected_prefix = [
        ("gate", "write_approval", "require_approval"),
        ("sandbox", "path_boundary", "allow"),
        ("state", "state_transition", "waiting_approval"),
        ("approval", "approval_requested", "pending"),
        ("checkpoint", "checkpoint_saved", "saved"),
    ]
    assert patch_rules[:5] == expected_prefix, patch_rules[:5]
    rest_rules = patch_rules[5:]
    for expected_item in (
        ("approval", "human_approval", "approved"),
        ("gate", "approval_validated", "allow"),
        ("approval", "approval_consumed", "consumed"),
        ("intent", "write_intent", "recorded"),
        ("execute", "execution", "allow"),
    ):
        assert expected_item in rest_rules, f"missing {expected_item} in {rest_rules}"
        idx = rest_rules.index(expected_item)
        rest_rules = rest_rules[idx + 1 :]

    state_events = [e for e in entries if e["phase"] == "state"]
    assert [(e["from_status"], e["to_status"]) for e in state_events] == [
        ("created", "running"),
        ("running", "waiting_approval"),
        ("waiting_approval", "running"),
        ("running", "waiting_approval"),
        ("waiting_approval", "running"),
        ("running", "completed"),
    ]
    for index, event in enumerate(state_events):
        upper = state_events[index + 1]["seq"] if index + 1 < len(state_events) else len(entries) + 1
        saves_between = [
            e for e in entries if event["seq"] < e["seq"] < upper and e["phase"] == "checkpoint"
        ]
        assert saves_between, f"no checkpoint audit after state transition {event['seq']}"

    stop_events = [e for e in entries if e["phase"] == "stop"]
    completed_transition = [e for e in state_events if e["to_status"] == "completed"][0]
    assert len(stop_events) == 1
    assert stop_events[0]["decision"] == "completed" and stop_events[0]["seq"] > completed_transition["seq"]
    checkpoint_events = [e for e in entries if e["phase"] == "checkpoint"]
    assert checkpoint_events[-1]["status"] == "completed"
