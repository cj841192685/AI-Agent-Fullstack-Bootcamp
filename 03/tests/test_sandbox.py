import os
import sys

import pytest

from guarded_harness.workspace import SandboxViolation, Workspace


@pytest.fixture()
def workspace(tmp_path):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "artifacts").mkdir()
    (root / "src" / "app.py").write_text("a = 1\nb = 2\n", encoding="utf-8")
    return Workspace(root)


def test_read_and_write_inside_workspace(workspace):
    assert workspace.read_text("src/app.py").startswith("a = 1")
    path = workspace.write_text("artifacts/out.txt", "hello", overwrite=True)
    assert path.exists()
    assert workspace.read_text("artifacts/out.txt") == "hello"


def test_relative_path_escape_is_rejected(workspace):
    with pytest.raises(SandboxViolation):
        workspace.resolve("../../etc/passwd")
    with pytest.raises(SandboxViolation):
        workspace.read_text("../outside.txt")


def test_absolute_path_escape_is_rejected(workspace):
    with pytest.raises(SandboxViolation):
        workspace.resolve("/etc/passwd")


def test_symlink_escape_is_rejected(workspace, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    os.symlink(outside, workspace.root / "src" / "link.txt")
    with pytest.raises(SandboxViolation):
        workspace.resolve("src/link.txt")


def test_apply_patch_requires_unique_match(workspace):
    path = workspace.apply_patch("src/app.py", "b = 2", "b = 3")
    assert "b = 3" in path.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        workspace.apply_patch("src/app.py", "not-there", "x")


def test_command_allowlist_and_timeout(workspace):
    result = workspace.run_command([sys.executable, "-c", "print('ok')"], timeout=5)
    assert result.ok
    assert "ok" in result.stdout
    with pytest.raises(SandboxViolation):
        workspace.run_command(["sh", "-c", "echo bad"])


def test_workspace_diff_tracks_changes(workspace):
    assert workspace.diff() == ""
    workspace.write_text("src/app.py", "a = 1\nb = 99\n", overwrite=True)
    diff = workspace.diff()
    assert "b = 99" in diff
    assert "b = 2" in diff
    assert workspace.changed_paths() == ["src/app.py"]


def test_source_digest_ignores_output_dirs(workspace):
    before = workspace.source_digest()
    workspace.write_text("artifacts/report.md", "# report", overwrite=True)
    assert workspace.source_digest() == before
    workspace.write_text("src/app.py", "a = 1\nb = 3\n", overwrite=True)
    assert workspace.source_digest() != before
