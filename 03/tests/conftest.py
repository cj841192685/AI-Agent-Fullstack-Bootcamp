from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "scripts")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from guarded_harness.workspace import Workspace
from support import PATCH_REPLACE, PATCH_SEARCH, contract, write_business_files

WORKER = ROOT / "scripts" / "recovery_worker.py"


@pytest.fixture()
def business(tmp_path):
    root = tmp_path / "repo"
    write_business_files(root)
    return Workspace(root)


@pytest.fixture()
def completion_contract():
    return contract()


@pytest.fixture()
def worker():
    def run(worker_args: list[str], *, expect_returncode: int = 0) -> tuple[dict, int]:
        proc = subprocess.run(
            [sys.executable, str(WORKER), *worker_args],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert proc.returncode == expect_returncode, (
            f"worker {worker_args} returncode={proc.returncode}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
        summary: dict = {}
        for line in proc.stdout.splitlines():
            if line.startswith("WORKER_JSON="):
                summary = json.loads(line[len("WORKER_JSON=") :])
        return summary, proc.returncode

    return run


@pytest.fixture()
def patch_pair():
    return PATCH_SEARCH, PATCH_REPLACE
