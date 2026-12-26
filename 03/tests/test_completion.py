from guarded_harness import FakeModel, GuardedHarness, tool_call_message
from guarded_harness.completion import CompletionContract
from guarded_harness.models import RunState, StopReason, TaskStatus, TestEvidence
from support import contract


def make_state(workspace, passed=True, digest=None):
    state = RunState(trace_id="t", task="fix", status=TaskStatus.RUNNING)
    digest = digest or workspace.source_digest()
    for scope in ("target", "boundary", "regression"):
        state.evidence[scope] = TestEvidence(
            scope=scope,
            passed=passed,
            command=["python", "-m", "pytest"],
            exit_code=0 if passed else 1,
            source_digest=digest,
        )
    return state


def prepare_fixed_and_report(workspace):
    workspace.apply_patch("src/session.py", "return now >= expires_at", "return issued_at <= now < expires_at")
    workspace.write_text("artifacts/report.md", "# 报告\n已修复。\n", overwrite=True)


def test_missing_artifact_blocks_completion(business):
    workspace = business
    workspace.apply_patch("src/session.py", "return now >= expires_at", "return issued_at <= now < expires_at")
    result = CompletionContract().evaluate(make_state(workspace), workspace)
    assert not result.ok and any("missing artifact" in item for item in result.missing)


def test_empty_artifact_blocks_completion(business):
    prepare_fixed_and_report(business)
    (business.root / "artifacts" / "report.md").write_text("", encoding="utf-8")
    result = CompletionContract().evaluate(make_state(business), business)
    assert not result.ok and any("empty artifact" in item for item in result.missing)


def test_missing_source_change_blocks_completion(business):
    business.write_text("artifacts/report.md", "# report\n", overwrite=True)
    result = CompletionContract().evaluate(make_state(business), business)
    assert not result.ok and any("no source change" in item for item in result.missing)


def test_modified_test_files_block_completion(business):
    prepare_fixed_and_report(business)
    business.write_text(
        "tests/test_session.py",
        "def test_target_x():\n    assert 1 == 1\n",
        overwrite=True,
    )
    result = CompletionContract().evaluate(make_state(business), business)
    assert not result.ok and any("test files were modified" in item for item in result.missing)


def test_stale_test_evidence_blocks_until_rerun_on_current_digest(business):
    prepare_fixed_and_report(business)
    state = make_state(business)
    business.apply_patch("src/session.py", "return issued_at <= now < expires_at", "return issued_at <= now < expires_at  # comment")
    result = CompletionContract().evaluate(state, business)
    assert not result.ok and result.stale_evidence

    # 只在当前摘要上重新测试并更新证据后才允许完成
    state = make_state(business)
    fresh = CompletionContract().evaluate(state, business)
    assert fresh.ok, fresh.reason


def test_failed_test_blocks_completion(business):
    prepare_fixed_and_report(business)
    result = CompletionContract().evaluate(make_state(business, passed=False), business)
    assert not result.ok and any("latest test failed" in item for item in result.missing)


def test_final_answer_without_deliverables_via_real_agent_cannot_enter_completed(business):
    h = GuardedHarness(business, completion=contract(), max_steps=2)
    result = h.run(
        "claim done without artifacts",
        model=FakeModel(
            [
                tool_call_message("no-deliv-1", "final_answer", {"answer": "done"}),
                tool_call_message("no-deliv-2", "final_answer", {"answer": "done again"}),
            ]
        ),
    )
    assert result.state.status is TaskStatus.FAILED and result.state.status is not TaskStatus.COMPLETED
    assert result.stop_reason is StopReason.COMPLETION_REJECTED
    assert any("missing artifact" in item for item in result.state.completion_missing)
