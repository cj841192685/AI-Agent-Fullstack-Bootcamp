"""Workspace 边界：路径解析、读写、diff 与命令执行。"""

from __future__ import annotations

import difflib
import hashlib
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

IGNORED_DIRS = {".git", ".harness", "__pycache__", ".pytest_cache", ".venv", "venv"}
MAX_READ_CHARS = 40_000


class SandboxViolation(PermissionError):
    """路径或命令越过 workspace 边界。"""


@dataclass
class CommandResult:
    command: list[str]
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


class Workspace:
    def __init__(
        self,
        root: str | Path,
        *,
        output_dirs: Iterable[str] = ("artifacts", "reports"),
        allowed_commands: Iterable[str] | None = None,
    ):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.output_dirs = tuple(d.strip("/") for d in output_dirs)
        self.allowed_commands = set(allowed_commands or {"pytest", "python", "python3"})
        self._baseline_texts: dict[str, str] = {}
        self.snapshot_baseline()

    def resolve(self, path: str | Path, *, must_exist: bool = False) -> Path:
        raw = Path(path)
        candidate = (self.root / raw).resolve() if not raw.is_absolute() else raw.resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise SandboxViolation(f"path escapes workspace: {path} -> {candidate}") from exc
        if must_exist and not candidate.exists():
            raise FileNotFoundError(str(candidate))
        return candidate

    def rel(self, path: Path) -> str:
        return str(path.resolve().relative_to(self.root)).replace(os.sep, "/")

    def is_output(self, rel_path: str) -> bool:
        return any(rel_path == d or rel_path.startswith(d + "/") for d in self.output_dirs)

    def _iter_files(self) -> Iterable[Path]:
        for path in self.root.rglob("*"):
            if path.is_dir() or path.is_symlink():
                continue
            if set(path.relative_to(self.root).parts) & IGNORED_DIRS:
                continue
            yield path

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

    def source_digest(self) -> str:
        """源码摘要，不含产物目录；测试证据据此判断是否过期。"""
        lines = []
        for path in self._iter_files():
            rel_path = self.rel(path)
            if self.is_output(rel_path):
                continue
            lines.append(f"{rel_path}:{hashlib.sha256(path.read_bytes()).hexdigest()}")
        return hashlib.sha256("\n".join(sorted(lines)).encode("utf-8")).hexdigest()

    def read_text(self, path: str, *, max_chars: int = MAX_READ_CHARS, start_line: int = 1, end_line: int | None = None) -> str:
        target = self.resolve(path, must_exist=True)
        if not target.is_file():
            raise IsADirectoryError(str(target))
        text = target.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        start = max(1, int(start_line))
        end = len(lines) if end_line is None else min(len(lines), int(end_line))
        chunk = "\n".join(lines[start - 1 : end])
        if len(chunk) > max_chars:
            chunk = chunk[:max_chars] + f"\n... truncated ({len(lines)} lines total)"
        return chunk

    def list_files(self, directory: str = ".", *, limit: int = 200) -> list[str]:
        base = self.resolve(directory, must_exist=True)
        if not base.is_dir():
            raise NotADirectoryError(str(base))
        result: list[str] = []
        for path in sorted(base.rglob("*")):
            if len(result) >= limit:
                break
            if path.is_dir() or path.is_symlink():
                continue
            if set(path.relative_to(self.root).parts) & IGNORED_DIRS:
                continue
            result.append(self.rel(path))
        return result

    def search_code(self, query: str, directory: str = ".", *, limit: int = 50) -> list[dict[str, object]]:
        base = self.resolve(directory, must_exist=True)
        hits: list[dict[str, object]] = []
        for path in sorted(base.rglob("*")):
            if len(hits) >= limit:
                break
            if not path.is_file() or path.is_symlink():
                continue
            if set(path.relative_to(self.root).parts) & IGNORED_DIRS:
                continue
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

    def run_command(self, command: list[str], *, timeout: float = 30.0, cwd: str = ".") -> CommandResult:
        if not command:
            raise ValueError("command must not be empty")
        if Path(command[0]).name not in self.allowed_commands:
            raise SandboxViolation(f"command not allowed: {command[0]}")
        workdir = self.resolve(cwd, must_exist=True)
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(self.root),
            "HOME": str(self.root),
            "LANG": os.environ.get("LANG", "C.UTF-8"),
        }
        try:
            proc = subprocess.run(
                command,
                cwd=str(workdir),
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
                shell=False,
            )
            return CommandResult(command, proc.returncode, proc.stdout[-8000:], proc.stderr[-8000:])
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout if isinstance(exc.stdout, str) else ""
            stderr = exc.stderr if isinstance(exc.stderr, str) else ""
            return CommandResult(command, 124, stdout[-8000:], stderr[-8000:], True)

    def run_tests(self, scope: str = "all", *, timeout: float = 60.0) -> CommandResult:
        args = [sys.executable, "-m", "pytest", "-q"]
        if scope and scope != "all":
            args.extend(["-k", scope])
        return self.run_command(args, timeout=timeout)
