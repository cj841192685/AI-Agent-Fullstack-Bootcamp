"""完成契约：完成由产物、未篡改测试与当前源码测试证据判定。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .models import RunState
from .workspace import SandboxViolation, Workspace


@dataclass
class CompletionResult:
    ok: bool
    missing: list[str] = field(default_factory=list)
    stale_evidence: list[str] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


class CompletionContract:
    def __init__(
        self,
        *,
        required_artifacts: tuple[str, ...] = ("artifacts/report.md",),
        required_test_scopes: tuple[str, ...] = ("target", "boundary", "regression"),
        require_source_change: bool = True,
        forbid_test_changes: bool = True,
        artifact_terms: tuple[str, ...] = (),
    ):
        self.required_artifacts = required_artifacts
        self.required_test_scopes = required_test_scopes
        self.require_source_change = require_source_change
        self.forbid_test_changes = forbid_test_changes
        self.artifact_terms = artifact_terms

    def evaluate(self, state: RunState, workspace: Workspace) -> CompletionResult:
        missing: list[str] = []
        stale: list[str] = []

        for artifact in self.required_artifacts:
            try:
                path = workspace.resolve(artifact)
            except SandboxViolation:
                missing.append(f"artifact path escapes or is protected: {artifact}")
                continue
            if not path.is_file():
                missing.append(f"missing artifact: {artifact}")
            elif path.stat().st_size == 0:
                missing.append(f"empty artifact: {artifact}")
            elif self.artifact_terms:
                text = path.read_text(encoding="utf-8", errors="replace")
                for term in self.artifact_terms:
                    if term not in text:
                        missing.append(f"artifact {artifact} lacks source-grounded term: {term}")

        changed = workspace.changed_paths()
        if self.require_source_change and not any(
            not workspace.is_output(path) and not path.startswith("tests/") for path in changed
        ):
            missing.append("workspace has no source change against baseline")
        if self.forbid_test_changes and any(path.startswith("tests/") for path in changed):
            missing.append("test files were modified after baseline")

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
        return CompletionResult(True, [], [], "artifacts, source change and current passing tests are all present")
