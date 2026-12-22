import os
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

ROOT = Path(__file__).parents[2]


def run_python(code: str) -> str:
    result = subprocess.run(
        [sys.executable, "-c", dedent(code)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    return result.stdout + result.stderr


def test_configured_logging_protects_existing_named_handlers() -> None:
    output = run_python("""
        import logging
        from cybertrace.core.logging import configure_logging

        provider = logging.getLogger("provider")
        provider.addHandler(logging.StreamHandler())
        provider.propagate = False
        configure_logging("INFO")
        provider.error("private fixture message")
    """)
    assert "private fixture message" not in output


def test_uncaught_thread_error_omits_message() -> None:
    output = run_python("""
        from threading import Thread
        from cybertrace.core.logging import configure_logging

        def work():
            raise ValueError("private fixture message")

        configure_logging("INFO")
        thread = Thread(target=work)
        thread.start()
        thread.join()
    """)
    assert "private fixture message" not in output


def test_database_gate_rejects_incomplete_success(tmp_path: Path) -> None:
    docker = tmp_path / "docker"
    docker.write_text('#!/bin/sh\nif [ "$1" = run ]; then echo "TOTAL checks=161 failed=0"; fi\n')
    docker.chmod(0o755)
    result = subprocess.run(
        ["make", "database"],
        cwd=ROOT,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert result.returncode != 0, result.stdout
