"""Runs the real Makefile with stub tools, failing one gate at a time."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
STUB = '#!/bin/sh\ncase "$(basename "$0") $*" in *"$FAIL_ON"*) exit 1;; esac\n'
GATES = [
    "uv sync",
    "ruff check",
    "ruff format --check",
    "mypy",
    "pytest",
    "check_frozen.sh",
    "db_check.sh",
    "db_check_migrated.sh",
    "dependency_audit.sh",
    "secret_scan.sh",
]


def run_check(folder: Path, fail_on: str) -> subprocess.CompletedProcess[str]:
    shutil.copy(ROOT / "Makefile", folder)
    (folder / "bin").mkdir()
    (folder / "scripts").mkdir()
    scripts = [f"scripts/{gate}" for gate in GATES if gate.endswith(".sh")]
    for name in ["bin/uv", *scripts]:
        path = folder / name
        path.write_text(STUB)
        path.chmod(0o755)
    env = {"PATH": f"{folder / 'bin'}:{os.environ['PATH']}", "FAIL_ON": fail_on}
    return subprocess.run(
        ["make", "check"],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_check_passes_when_every_gate_passes(tmp_path: Path) -> None:
    result = run_check(tmp_path, "nothing-fails")
    assert result.returncode == 0, result.stderr
    assert "all gates passed" in result.stdout


@pytest.mark.parametrize("gate", GATES)
def test_check_fails_when_one_gate_fails(tmp_path: Path, gate: str) -> None:
    result = run_check(tmp_path, gate)
    assert result.returncode != 0
    assert "all gates passed" not in result.stdout
