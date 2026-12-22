"""Gate scripts must fail when a tool exits 0 without finishing its work."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]


def run_script(name: str, stubs: Path, tool: str, stub: str) -> subprocess.CompletedProcess[str]:
    path = stubs / tool
    path.write_text(f"#!/bin/sh\n{stub}\n")
    path.chmod(0o755)
    return subprocess.run(
        ["bash", str(ROOT / "scripts" / name)],
        env={**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


@pytest.mark.parametrize(
    ("last_line", "exit_status", "passes"),
    [
        ("TOTAL checks=162 failed=0", 0, True),
        ("TOTAL checks=162 failed=0", 1, False),
        ("TOTAL checks=1620 failed=0", 0, False),
        ("", 0, False),
    ],
)
def test_database_gate_needs_the_exact_summary_and_a_clean_exit(
    tmp_path: Path, last_line: str, exit_status: int, passes: bool
) -> None:
    stub = f'if [ "$1" = run ]; then echo "{last_line}"; exit {exit_status}; fi'
    result = run_script("db_check.sh", tmp_path, "docker", stub)
    assert (result.returncode == 0) is passes, result.stdout + result.stderr


def test_audit_fails_when_a_package_is_skipped(tmp_path: Path) -> None:
    # pip-audit exits 0 after skipping a package unless it is given --strict.
    stub = 'case "$*" in *pip-audit*--strict*) exit 1;; esac'
    result = run_script("dependency_audit.sh", tmp_path, "uv", stub)
    assert result.returncode != 0


@pytest.mark.parametrize(
    "problem", ["ERR [git] fatal: bad object", "WRN skipping file: permission denied"]
)
def test_secret_scan_fails_when_the_scan_is_incomplete(tmp_path: Path, problem: str) -> None:
    stub = f'if [ "$1" = run ]; then echo "{problem}" >&2; fi'
    result = run_script("secret_scan.sh", tmp_path, "docker", stub)
    assert result.returncode != 0
    assert problem in result.stderr
