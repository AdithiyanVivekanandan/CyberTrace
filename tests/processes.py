"""Starts the real processes of the backend, so that a test can kill them."""

import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from cybertrace.db.logins import LOGINS
from tests.conftest import PostgresServer


def environment(server: PostgresServer, **extra: str) -> dict[str, str]:
    passwords = {f"CYBERTRACE_{x.password_setting.upper()}": f"fake-{x.name}" for x in LOGINS}
    return {
        "PATH": os.environ["PATH"],
        "POSTGRES_PORT": str(server.port),
        "CYBERTRACE_ENVIRONMENT": "dev",
        **passwords,
        **extra,
    }


@contextmanager
def running(settings: dict[str, str], *arguments: str) -> Iterator[subprocess.Popen[str]]:
    """Run python -m with these arguments. Whatever happens, it does not outlive the test."""
    command = [sys.executable, "-m", *arguments]
    with subprocess.Popen(command, env=settings, stdout=subprocess.PIPE, text=True) as process:
        try:
            yield process
        finally:
            process.kill()


def wait_until(condition: Callable[[], object], seconds: float = 20) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "this never happened"
        time.sleep(0.02)
