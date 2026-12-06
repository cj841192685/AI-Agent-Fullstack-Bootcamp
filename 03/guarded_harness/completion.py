"""完成契约：完成由证据判定，不由模型声明。"""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import RunState
from .workspace import SandboxViolation, Workspace


@dataclass
class CompletionResult:
    ok: bool
    missing: list[str] = field(default_factory=list)
    stale_evidence: list[str] = field(default_factory=list)
    reason: str = ""


class CompletionContract:
    def __init__(
        self,
        *,
        required_artifacts: tuple[str, ...] = ("artifacts/report.md",),
        required_test_scopes: tuple[str, ...] = ("target", "boundary", "regression"),
        require_source_change: bool = True,
    ):
        self.required_artifacts = required_artifacts
        self.required_test_scopes = required_test_scopes
        self.require_source_change = require_source_change

    def evaluate(self, state: RunState, workspace: Workspace) -> CompletionResult:
        missing: list[str] = []
        stale: list[str] = []

        for artifact in self.required_artifacts:
            try:
                path = workspace.resolve(artifact)
            except SandboxViolation:
                missing.append(f"artifact path escapes workspace: {artifact}")
                continue
            if not path.is_file():
                missing.append(f"missing artifact: {artifact}")
            elif path.stat().st_size == 0:
                missing.append(f"empty artifact: {artifact}")

        changed = workspace.changed_paths()
        if self.require_source_change and not any(not workspace.is_output(path) for path in changed):
            missing.append("workspace has no source change against baseline")

        current_digest = workspace.source_digest()
        for scope in self.required_test_scopes:
            evidence = state.evidence.get(scope)
            if evidence is None:
                missing.append(f"missing test evidence: {scope}")
                continue
            if not evidence.passed:
                missing.append(f"latest test failed: {scope}")
                continue
            if evidence.source_digest != current_digest:
                stale.append(f"stale test evidence: {scope} was run against a different source digest")

        if stale:
            return CompletionResult(False, missing, stale, "tests passed for an older workspace; rerun current version")
        if missing:
            return CompletionResult(False, missing, [], "; ".join(missing))
        parts = ["artifacts"]
        if self.require_source_change:
            parts.append("source change")
        parts.append("fresh tests")
        reason = ", ".join(parts[:-1]) + " and " + parts[-1] + " are all present"
        return CompletionResult(True, [], [], reason)
