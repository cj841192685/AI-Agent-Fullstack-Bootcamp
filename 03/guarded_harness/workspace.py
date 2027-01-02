"""Workspace 边界：路径与敏感文件规则、读写、diff 与受约束的子进程执行。"""

from __future__ import annotations

import difflib
import hashlib
import os
import re
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable

IGNORED_DIRS = {".git", ".harness", "__pycache__", ".pytest_cache", ".venv", "venv"}
MAX_READ_CHARS = 40_000
MAX_OUTPUT_CHARS = 8_000
TRUNCATED_MARKER = "[TRUNCATED]"
SENSITIVE_DIR_NAMES = {"secrets", ".secrets"}
SENSITIVE_FILE_NAMES = {".env", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}
SENSITIVE_SUFFIXES = {".pem", ".key"}
ALLOWED_PYTHON_LAUNCHERS = ("python", "python3", sys.executable)
ALLOWED_TEST_SCOPES = ("all", "target", "boundary", "regression")


class SandboxViolation(PermissionError):
    """路径或命令越过沙箱规则。"""

    def __init__(self, message: str, rule: str = "path_escape"):
        super().__init__(message)
        self.rule = rule


def is_sensitive_path(rel_path: str) -> bool:
    """统一判断敏感路径；读、写、检索、命令目标与快照共用。"""
    parts = PurePosixPath(rel_path.replace(os.sep, "/")).parts
    for part in parts:
        lower = part.lower()
        if lower in SENSITIVE_DIR_NAMES or lower == ".git" or lower == ".harness":
            return True
        if lower == ".env" or lower.startswith(".env.") or lower in SENSITIVE_FILE_NAMES:
            return True
        if PurePosixPath(lower).suffix in SENSITIVE_SUFFIXES:
            return True
    return False


def _truncate_tail(text: str, max_chars: int) -> tuple[str, bool]:
    if len(text) <= max_chars:
        return text, False
    omitted = len(text) - max_chars
    marker = f"\n{TRUNCATED_MARKER} omitted {omitted} chars, showing last {max_chars} chars\n"
    return marker + text[-max_chars:], True


def sandbox_environment(root: Path) -> dict[str, str]:
    """子进程环境白名单：仅传基础运行变量，不继承父进程凭据与密钥。"""
    return {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(root),
        "HOME": str(root),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
    }


@dataclass
class CommandResult:
    command: list[str]
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    cancelled: bool = False
    truncated: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and not self.cancelled


class Workspace:
    def __init__(
        self,
        root: str | Path,
        *,
        output_dirs: Iterable[str] = ("artifacts", "reports"),
    ):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.output_dirs = tuple(d.strip("/") for d in output_dirs)
        self._baseline_texts: dict[str, str] = {}
        self.snapshot_baseline()

    def resolve(self, path: str | Path, *, must_exist: bool = False) -> Path:
        raw = Path(path)
        candidate = (self.root / raw).resolve() if not raw.is_absolute() else raw.resolve()
        try:
            rel_path = candidate.relative_to(self.root).as_posix()
        except ValueError as exc:
            raise SandboxViolation(f"path escapes workspace: {path} -> {candidate}", "path_escape") from exc
        if is_sensitive_path(rel_path):
            raise SandboxViolation(f"sensitive path is not allowed: {rel_path}", "protected_path")
        if must_exist and not candidate.exists():
            raise FileNotFoundError(str(candidate))
        return candidate

    def rel(self, path: Path) -> str:
        return path.resolve().relative_to(self.root).as_posix()

    def is_output(self, rel_path: str) -> bool:
        return any(rel_path == d or rel_path.startswith(d + "/") for d in self.output_dirs)

    def _iter_files_under(self, base: Path) -> Iterable[Path]:
        for current, dirs, files in os.walk(base, followlinks=False):
            dirs[:] = sorted(
                d
                for d in dirs
                if d not in IGNORED_DIRS and not is_sensitive_path(d)
            )
            for name in sorted(files):
                path = Path(current) / name
                if path.is_symlink() or not path.is_file():
                    continue
                try:
                    rel_path = path.relative_to(self.root).as_posix()
                except ValueError:
                    continue
                if is_sensitive_path(rel_path):
                    continue
                yield path

    def _iter_files(self) -> Iterable[Path]:
        return self._iter_files_under(self.root)

    def current_texts(self) -> dict[str, str]:
        return {self.rel(p): p.read_text(encoding="utf-8", errors="replace") for p in self._iter_files()}

    def snapshot_baseline(self) -> dict[str, str]:
        self._baseline_texts = self.current_texts()
        return dict(self._baseline_texts)

    def restore_baseline(self, texts: dict[str, str]) -> None:
        self._baseline_texts = dict(texts)

    def changed_paths(self) -> list[str]:
        current = self.current_texts()
        paths = set(self._baseline_texts) | set(current)
        return sorted(path for path in paths if self._baseline_texts.get(path) != current.get(path))

    def diff(self) -> str:
        """基线到当前工作区的 unified diff。"""
        current = self.current_texts()
        chunks: list[str] = []
        for rel_path in self.changed_paths():
            chunks.extend(
                difflib.unified_diff(
                    self._baseline_texts.get(rel_path, "").splitlines(keepends=True),
                    current.get(rel_path, "").splitlines(keepends=True),
                    fromfile=f"a/{rel_path}",
                    tofile=f"b/{rel_path}",
                )
            )
        return "".join(chunks)

    def _digest(self, paths: Iterable[Path]) -> str:
        lines = []
        for path in paths:
            rel_path = self.rel(path)
            lines.append(f"{rel_path}:{hashlib.sha256(path.read_bytes()).hexdigest()}")
        return hashlib.sha256("\n".join(sorted(lines)).encode("utf-8")).hexdigest()

    def source_digest(self) -> str:
        """源码与测试摘要，不含交付产物；测试证据据此判断是否过期。"""
        return self._digest(p for p in self._iter_files() if not self.is_output(self.rel(p)))

    def workspace_digest(self) -> str:
        """全工作区摘要（忽略内部状态与缓存），用于跨进程恢复核对。"""
        return self._digest(self._iter_files())

    def read_chunk(
        self,
        path: str,
        *,
        max_chars: int = MAX_READ_CHARS,
        start_line: int = 1,
        end_line: int | None = None,
    ) -> tuple[str, bool]:
        target = self.resolve(path, must_exist=True)
        if not target.is_file():
            raise IsADirectoryError(str(target))
        text = target.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        start = max(1, int(start_line))
        end = len(lines) if end_line is None else min(len(lines), int(end_line))
        chunk = "\n".join(lines[start - 1 : end])
        if len(chunk) <= max_chars:
            return chunk, False
        marker = f"\n{TRUNCATED_MARKER} total {len(lines)} lines, showing first {max_chars} chars\n"
        return chunk[:max_chars] + marker, True

    def read_text(self, path: str, *, max_chars: int = MAX_READ_CHARS, start_line: int = 1, end_line: int | None = None) -> str:
        chunk, _ = self.read_chunk(path, max_chars=max_chars, start_line=start_line, end_line=end_line)
        return chunk

    def list_files(self, directory: str = ".", *, limit: int = 200) -> list[str]:
        base = self.resolve(directory, must_exist=True)
        if not base.is_dir():
            raise NotADirectoryError(str(base))
        result: list[str] = []
        for path in self._iter_files_under(base):
            if len(result) >= limit:
                break
            result.append(self.rel(path))
        return result

    def search_code(self, query: str, directory: str = ".", *, limit: int = 50) -> list[dict[str, object]]:
        base = self.resolve(directory, must_exist=True)
        hits: list[dict[str, object]] = []
        for path in self._iter_files_under(base):
            if len(hits) >= limit:
                break
            text = path.read_text(encoding="utf-8", errors="replace")
            for lineno, line in enumerate(text.splitlines(), 1):
                if query in line:
                    hits.append({"path": self.rel(path), "line": lineno, "text": line[:300]})
                    if len(hits) >= limit:
                        break
        return hits

    def write_text(self, path: str, content: str, *, overwrite: bool = False) -> Path:
        target = self.resolve(path)
        if target.exists() and not overwrite:
            raise FileExistsError(f"refusing to overwrite existing file: {path}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def apply_patch(self, path: str, search: str, replace: str) -> Path:
        target = self.resolve(path, must_exist=True)
        text = target.read_text(encoding="utf-8", errors="replace")
        if search not in text:
            raise ValueError("patch search block did not match the current file content")
        if text.count(search) != 1:
            raise ValueError("patch search block is ambiguous; provide a unique block")
        return self.write_text(path, text.replace(search, replace, 1), overwrite=True)

    def validate_command(self, command: list[str], *, cwd: str = ".") -> None:
        """仅允许 python -m pytest [-q] [tests 内安全相对目标]，禁止任意 -c、shell 与越界参数。"""
        if not isinstance(command, list) or not command or not all(isinstance(item, str) for item in command):
            raise SandboxViolation("command must be a non-empty string list", "command_not_allowed")
        if command[0] not in ALLOWED_PYTHON_LAUNCHERS or command[1:3] != ["-m", "pytest"]:
            raise SandboxViolation(f"only 'python -m pytest' is allowed: {command}", "command_not_allowed")
        workdir = self.resolve(cwd, must_exist=True)
        if not workdir.is_dir():
            raise SandboxViolation(f"cwd is not a directory: {cwd}", "command_not_allowed")
        for token in command[3:]:
            if token == "-q":
                continue
            if token.startswith("-"):
                raise SandboxViolation(f"pytest option is not allowed: {token}", "command_not_allowed")
            target = (workdir / token).resolve()
            try:
                rel_target = target.relative_to(self.root).as_posix()
            except ValueError as exc:
                raise SandboxViolation(f"test target escapes workspace: {token}", "path_escape") from exc
            if is_sensitive_path(rel_target):
                raise SandboxViolation(f"sensitive test target: {rel_target}", "protected_path")
            in_tests = rel_target == "tests" or rel_target.startswith("tests/")
            if not in_tests or not target.exists():
                raise SandboxViolation(f"test target must be an existing path under tests/: {token}", "command_not_allowed")
            if target.is_file() and target.suffix != ".py":
                raise SandboxViolation(f"test target must be a .py file: {rel_target}", "command_not_allowed")

    def run_command(
        self,
        command: list[str],
        *,
        timeout: float = 30.0,
        cwd: str = ".",
        cancel_event: threading.Event | None = None,
        max_output_chars: int = MAX_OUTPUT_CHARS,
    ) -> CommandResult:
        self.validate_command(command, cwd=cwd)
        argv = list(command)
        argv[0] = sys.executable
        return self._run_process(
            argv,
            timeout=timeout,
            cwd=cwd,
            cancel_event=cancel_event,
            max_output_chars=max_output_chars,
            display_command=command,
        )

    def run_tests(
        self,
        scope: str = "all",
        *,
        timeout: float = 60.0,
        cancel_event: threading.Event | None = None,
        max_output_chars: int = MAX_OUTPUT_CHARS,
    ) -> CommandResult:
        if scope != "all" and not re.fullmatch(r"[A-Za-z0-9_]+", scope):
            raise SandboxViolation(f"invalid test scope: {scope}", "command_not_allowed")
        argv = [sys.executable, "-m", "pytest", "-q"]
        if scope != "all":
            argv.extend(["-k", scope])
        argv.append("tests")
        return self._run_process(
            argv,
            timeout=timeout,
            cwd=".",
            cancel_event=cancel_event,
            max_output_chars=max_output_chars,
        )

    @staticmethod
    def _kill_group(proc: subprocess.Popen) -> None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def _run_process(
        self,
        argv: list[str],
        *,
        timeout: float,
        cwd: str,
        cancel_event: threading.Event | None,
        max_output_chars: int,
        display_command: list[str] | None = None,
    ) -> CommandResult:
        workdir = self.resolve(cwd, must_exist=True)
        env = sandbox_environment(self.root)
        shown = display_command if display_command is not None else argv
        if cancel_event is not None and cancel_event.is_set():
            return CommandResult(shown, 130, "", "cancelled before start", cancelled=True)
        proc = subprocess.Popen(
            argv,
            cwd=str(workdir),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
            env=env,
            shell=False,
        )
        deadline = time.monotonic() + timeout
        timed_out = False
        cancelled = False
        stdout = ""
        stderr = ""
        while True:
            if cancel_event is not None and cancel_event.is_set():
                self._kill_group(proc)
                stdout, stderr = proc.communicate()
                cancelled = True
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._kill_group(proc)
                stdout, stderr = proc.communicate()
                timed_out = True
                break
            try:
                stdout, stderr = proc.communicate(timeout=min(0.05, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        out_text, out_cut = _truncate_tail(stdout, max_output_chars)
        err_text, err_cut = _truncate_tail(stderr, max_output_chars)
        exit_code = 124 if timed_out else (130 if cancelled else int(proc.returncode))
        return CommandResult(
            shown,
            exit_code,
            out_text,
            err_text,
            timed_out=timed_out,
            cancelled=cancelled,
            truncated=out_cut or err_cut,
        )
