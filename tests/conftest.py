import os
import secrets
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass, field

import psycopg
import pytest

START_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class PostgresServer:
    """A throwaway server. The superuser is for setup only; it bypasses row-level security."""

    port: int
    superuser_password: str = field(repr=False)

    def connect_as_superuser(self) -> psycopg.Connection:
        return psycopg.connect(
            host="127.0.0.1",
            port=self.port,
            user="postgres",
            password=self.superuser_password,
            dbname="postgres",
            connect_timeout=5,
            autocommit=True,
        )


def docker(*arguments: str, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(
        ["docker", *arguments], env=env, capture_output=True, text=True, timeout=300, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(f"docker {arguments[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def wait_until_ready(server: PostgresServer) -> None:
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while True:
        try:
            server.connect_as_superuser().close()
        except psycopg.OperationalError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.1)
        else:
            return


@pytest.fixture(scope="session")
def postgres_server() -> Iterator[PostgresServer]:
    """One fresh PostgreSQL 16 per test run, on a random localhost port, stored in memory."""
    password = secrets.token_urlsafe(24)
    container = docker(
        "run",
        "--detach",
        "--label=cybertrace.purpose=test",
        "--publish=127.0.0.1::5432",
        "--tmpfs=/var/lib/postgresql/data",
        "--env=POSTGRES_PASSWORD",
        "--env=POSTGRES_INITDB_ARGS=--encoding=UTF8 --locale=C.UTF-8",
        "postgres:16",
        env={**os.environ, "POSTGRES_PASSWORD": password},
    )
    try:
        port = int(docker("port", container, "5432/tcp").rsplit(":", 1)[1])
        server = PostgresServer(port, password)
        wait_until_ready(server)
        yield server
    finally:
        docker("rm", "--force", "--volumes", container)
