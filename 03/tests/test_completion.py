from guarded_harness.completion import CompletionContract
from guarded_harness.models import RunState, TaskStatus, TestEvidence
from guarded_harness.workspace import Workspace


def make_workspace(tmp_path):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "artifacts").mkdir()
    (root / "src" / "app.py").write_text("value = 1\n", encoding="utf-8")
    return Workspace(root)


def make_state(workspace, passed=True, digest=None):
    state = RunState(trace_id="t", task="fix", status=TaskStatus.RUNNING)
    digest = digest or workspace.source_digest()
    for scope in ("target", "boundary", "regression"):
        state.evidence[scope] = TestEvidence(
            scope=scope,
            passed=passed,
            command=["pytest", "-q"],
            exit_code=0 if passed else 1,
            source_digest=digest,
        )
    return state


def test_missing_artifact_blocks_completion(tmp_path):
    workspace = make_workspace(tmp_path)
    result = CompletionContract().evaluate(make_state(workspace), workspace)
    assert not result.ok
    assert any("missing artifact" in item for item in result.missing)


def test_missing_source_change_blocks_completion(tmp_path):
    workspace = make_workspace(tmp_path)
    workspace.write_text("artifacts/report.md", "# report", overwrite=True)
    result = CompletionContract().evaluate(make_state(workspace), workspace)
    assert not result.ok
    assert any("no source change" in item for item in result.missing)


def test_stale_test_evidence_blocks_completion(tmp_path):
    workspace = make_workspace(tmp_path)
    workspace.write_text("artifacts/report.md", "# report", overwrite=True)
    workspace.write_text("src/app.py", "value = 2\n", overwrite=True)
    state = make_state(workspace)
    workspace.write_text("src/app.py", "value = 3\n", overwrite=True)
    result = CompletionContract().evaluate(state, workspace)
    assert not result.ok
    assert result.stale_evidence


def test_fresh_artifact_source_change_and_tests_pass(tmp_path):
    workspace = make_workspace(tmp_path)
    workspace.write_text("artifacts/report.md", "# report", overwrite=True)
    workspace.write_text("src/app.py", "value = 2\n", overwrite=True)
    result = CompletionContract().evaluate(make_state(workspace), workspace)
    assert result.ok, result


def test_failed_test_blocks_completion(tmp_path):
    workspace = make_workspace(tmp_path)
    workspace.write_text("artifacts/report.md", "# report", overwrite=True)
    workspace.write_text("src/app.py", "value = 2\n", overwrite=True)
    result = CompletionContract().evaluate(make_state(workspace, passed=False), workspace)
    assert not result.ok
    assert any("latest test failed" in item for item in result.missing)
