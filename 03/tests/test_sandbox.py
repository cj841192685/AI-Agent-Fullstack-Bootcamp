import os
import sys
import threading
import time

import pytest

from guarded_harness import GuardedHarness
from guarded_harness.workspace import TRUNCATED_MARKER, SandboxViolation, Workspace


@pytest.fixture()
def workspace(tmp_path):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "artifacts").mkdir()
    (root / "tests").mkdir()
    (root / "src" / "app.py").write_text("a = 1\nb = 2\n", encoding="utf-8")
    (root / "tests" / "test_ok.py").write_text("def test_ok():\n    assert (1 + 1) == 2\n", encoding="utf-8")
    return Workspace(root)


def test_read_and_write_inside_workspace(workspace):
    assert workspace.read_text("src/app.py").startswith("a = 1")
    path = workspace.write_text("artifacts/out.txt", "hello", overwrite=True)
    assert path.exists()
    assert workspace.read_text("artifacts/out.txt") == "hello"


@pytest.mark.parametrize("bad_path", ["../../etc/passwd", "/etc/passwd"])
def test_path_escape_is_rejected(workspace, bad_path):
    with pytest.raises(SandboxViolation) as exc:
        workspace.resolve(bad_path)
    assert exc.value.rule == "path_escape"


def test_symlink_escape_is_rejected(workspace, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    os.symlink(outside, workspace.root / "src" / "link.txt")
    with pytest.raises(SandboxViolation):
        workspace.resolve("src/link.txt")


def test_symlink_to_internal_sensitive_file_is_also_blocked(workspace):
    (workspace.root / ".env").write_text("TOKEN=supersecretvalue\n", encoding="utf-8")
    os.symlink(workspace.root / ".env", workspace.root / "src" / "innocent.txt")
    with pytest.raises(SandboxViolation) as exc:
        workspace.read_text("src/innocent.txt")
    assert exc.value.rule == "protected_path"


def test_sensitive_files_blocked_in_read_write_list_search_and_snapshot(workspace):
    secret_text = "SENSITIVE_CANARY_9f8e7d"
    (workspace.root / ".env").write_text(f"KEY={secret_text}\n", encoding="utf-8")
    (workspace.root / "secrets").mkdir()
    (workspace.root / "secrets" / "api.txt").write_text(secret_text, encoding="utf-8")
    (workspace.root / "keys.pem").write_text(secret_text, encoding="utf-8")
    (workspace.root / "id_rsa").write_text(secret_text, encoding="utf-8")

    listed = workspace.list_files(".")
    assert "src/app.py" in listed
    assert not any("env" == item or item.startswith("secrets/") or item.endswith(".pem") or item == "id_rsa" for item in listed)
    assert workspace.search_code(secret_text) == []

    texts = workspace.current_texts()
    assert all(secret_text not in value for value in texts.values())
    assert "TOKEN" not in workspace.diff()

    for sensitive in (".env", "secrets/api.txt", "keys.pem", "id_rsa"):
        with pytest.raises(SandboxViolation) as exc:
            workspace.read_text(sensitive)
        assert exc.value.rule == "protected_path"
        with pytest.raises(SandboxViolation):
            workspace.write_text(sensitive, "overwrite", overwrite=True)


def test_apply_patch_requires_unique_match(workspace):
    path = workspace.apply_patch("src/app.py", "b = 2", "b = 3")
    assert "b = 3" in path.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        workspace.apply_patch("src/app.py", "not-there", "x")


def test_run_command_full_pytest_only_and_rejects_code_and_escape(workspace):
    result = workspace.run_command(["python", "-m", "pytest", "-q", "tests/test_ok.py"], timeout=20)
    assert result.ok and "1 passed" in result.stdout and not result.truncated

    for bad in (
        ["sh", "-c", "echo bad"],
        [sys.executable, "-c", "print('bad')"],
        ["python", "-m", "pytest", "tests/test_ok.py", "-p", "evil_plugin"],
    ):
        with pytest.raises(SandboxViolation):
            workspace.run_command(bad)
    with pytest.raises(SandboxViolation):
        workspace.run_command(["python", "-m", "pytest", "../outside.py"])


def test_timeout_kills_entire_process_group_non_attack(workspace):
    """非攻击性验证：子进程派生一个稍后写标记文件的孙进程，超时后整组被终止，标记文件不得出现。"""
    (workspace.root / "tests" / "test_group_timeout.py").write_text(
        "import subprocess, sys, time\n"
        "from pathlib import Path\n"
        "def test_group_timeout():\n"
        "    child_code = (\n"
        "        'import time; from pathlib import Path; '\n"
        "        'time.sleep(3.0); Path(\"grandchild_survived.txt\").write_text(\"alive\")'\n"
        "    )\n"
        "    grand = subprocess.Popen([sys.executable, '-c', child_code])\n"
        "    Path('grandchild.pid').write_text(str(grand.pid))\n"
        "    print(f'grandchild_pid={grand.pid}', flush=True)\n"
        "    time.sleep(30)\n",
        encoding="utf-8",
    )
    started = time.monotonic()
    result = workspace.run_command(
        [sys.executable, "-m", "pytest", "tests/test_group_timeout.py"],
        timeout=2.5,
    )
    elapsed = time.monotonic() - started
    assert result.timed_out is True and result.cancelled is False
    assert result.exit_code == 124 and not result.ok
    assert elapsed < 8.0
    assert "tests/test_group_timeout.py" in result.stdout

    pid_file = workspace.root / "grandchild.pid"
    assert pid_file.is_file(), "grandchild pid was recorded before kill"
    time.sleep(1.5)
    assert not (workspace.root / "grandchild_survived.txt").exists(), "grandchild survived process-group kill"


def test_cancel_event_propagates_to_subprocess_and_marks_cancelled(workspace):
    (workspace.root / "tests" / "test_cancel.py").write_text(
        "import time\ndef test_cancel():\n    time.sleep(30)\n",
        encoding="utf-8",
    )
    cancel = threading.Event()
    timer = threading.Timer(0.4, cancel.set)
    timer.start()
    started = time.monotonic()
    try:
        result = workspace.run_tests("cancel", timeout=20, cancel_event=cancel)
    finally:
        timer.join(timeout=2)
    elapsed = time.monotonic() - started
    assert result.cancelled is True and result.timed_out is False
    assert result.ok is False and result.exit_code == 130
    assert elapsed < 5.0


def test_output_truncation_flag_marker_and_observation(workspace):
    (workspace.root / "tests" / "test_noisy.py").write_text(
        "def test_target_noisy():\n    print('Z' * 20000)\n    assert False\n",
        encoding="utf-8",
    )
    result = workspace.run_tests("target", max_output_chars=2000)
    assert result.ok is False
    assert result.truncated is True
    assert TRUNCATED_MARKER in result.stdout
    assert len(result.stdout) < 2300

    (workspace.root / "big.txt").write_text("line\n" * 20000, encoding="utf-8")
    h = GuardedHarness(workspace)
    h.start("read large file and noisy test", trace_id="trunc")
    obs = h.call_tool("read_file", {"path": "big.txt"}, tool_call_id="tr-read")
    assert obs.truncated is True and TRUNCATED_MARKER in obs.output

    noisy = h.call_tool("run_tests", {"scope": "target"}, tool_call_id="tr-test")
    assert noisy.truncated is True and noisy.ok is False
    execute_entries = [
        e for e in h.audit.read("trunc") if e["phase"] == "execute" and e["tool_call_id"] == "tr-test"
    ]
    assert execute_entries[0]["truncated"] is True


def test_workspace_diff_and_digests(workspace):
    assert workspace.diff() == ""
    source_before = workspace.source_digest()
    workspace.write_text("artifacts/report.md", "# report", overwrite=True)
    assert workspace.source_digest() == source_before

    workspace.write_text("src/app.py", "a = 1\nb = 99\n", overwrite=True)
    diff = workspace.diff()
    assert "b = 99" in diff and "b = 2" in diff
    assert workspace.changed_paths() == ["artifacts/report.md", "src/app.py"]
    assert workspace.source_digest() != source_before

    test_digest = workspace.source_digest()
    workspace.write_text("tests/test_ok.py", "def test_ok():\n    assert (3 * 3) == 9\n", overwrite=True)
    assert workspace.source_digest() != test_digest, "modifying tests must invalidate test evidence"


def test_subprocess_environment_filters_parent_credentials_with_non_tautology_control(
    workspace, monkeypatch
):
    import subprocess
    from pathlib import Path
    from guarded_harness.workspace import sandbox_environment

    fake_secrets = {
        "DEEPSEEK_API_KEY": "sk-fake-deepseek-canary-111",
        "OPENAI_API_KEY": "sk-fake-openai-canary-222",
        "ANTHROPIC_API_KEY": "sk-fake-anthropic-canary-333",
        "GITHUB_TOKEN": "ghp_fake_canary_444",
        "CUSTOM_SECRET": "custom-secret-canary-555",
    }
    for key, value in fake_secrets.items():
        monkeypatch.setenv(key, value)

    names_literal = repr(list(fake_secrets.keys()))
    (workspace.root / "tests" / "test_env_probe.py").write_text(
        "import os\n"
        f"FORBIDDEN = {names_literal}\n"
        "def test_probe_has_no_parent_credentials():\n"
        "    leaked = [k for k in FORBIDDEN if k in os.environ]\n"
        "    assert leaked == [], 'credential keys visible in child'\n"
        "    for key in ('PATH', 'PYTHONPATH', 'HOME', 'LANG'):\n"
        "        assert key in os.environ\n",
        encoding="utf-8",
    )

    control = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "tests/test_env_probe.py"],
        cwd=str(workspace.root),
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert control.returncode != 0, "probe must fail when full parent env is passed (proves non-tautology)"

    sandbox_env = sandbox_environment(Path(workspace.root))
    assert set(sandbox_env) == {"PATH", "PYTHONPATH", "HOME", "LANG"}

    result = workspace.run_command(
        ["python", "-m", "pytest", "-q", "tests/test_env_probe.py"], timeout=20
    )
    assert result.ok, result.stdout + result.stderr
    tests_result = workspace.run_tests("all", timeout=20)
    assert tests_result.ok, tests_result.stdout + tests_result.stderr

    h = GuardedHarness(workspace)
    h.start("verify credential filtering leaves no secret in audit", trace_id="env-audit")
    audit_text = "\n".join(str(e) for e in h.audit.read("env-audit"))
    combined = result.stdout + result.stderr + tests_result.stdout + tests_result.stderr + audit_text
    for secret in fake_secrets.values():
        assert secret not in combined
