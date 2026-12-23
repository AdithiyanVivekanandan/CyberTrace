import os
import secrets
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

import psycopg
import pytest
from pydantic import SecretStr

from cybertrace.core.config import DatabaseSettings
from cybertrace.db.logins import LOGINS, Login
from cybertrace.db.migrate import migrate
from cybertrace.domains.conversations import policy

START_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class PostgresServer:
    """A throwaway server. The superuser is for setup only; it bypasses row-level security."""

    port: int
    superuser_password: str = field(repr=False)
    container: str

    def connect_as_superuser(self, database: str = "postgres") -> psycopg.Connection:
        return psycopg.connect(
            host="127.0.0.1",
            port=self.port,
            user="postgres",
            password=self.superuser_password,
            dbname=database,
            connect_timeout=5,
            autocommit=True,
        )

    def settings(self) -> DatabaseSettings:
        passwords = {login.password_setting: SecretStr(f"fake-{login.name}") for login in LOGINS}
        return DatabaseSettings.model_validate(
            {
                "POSTGRES_PASSWORD": self.superuser_password,
                "evidence_db_host": "127.0.0.1",
                "evidence_db_port": self.port,
                "case_db_host": "127.0.0.1",
                "case_db_port": self.port,
                **passwords,
            }
        )


def connect_login(
    server: PostgresServer, login: Login, database: str | None = None
) -> psycopg.Connection:
    """Connect as a runtime login, to its own database unless another is named."""
    return psycopg.connect(
        host="127.0.0.1",
        port=server.port,
        user=login.name,
        password=f"fake-{login.name}",
        dbname=database or login.database,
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


@contextmanager
def start_postgres() -> Iterator[PostgresServer]:
    """Start a fresh PostgreSQL 16 on a random localhost port, stored in memory."""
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
        server = PostgresServer(port, password, container)
        wait_until_ready(server)
        yield server
    finally:
        docker("rm", "--force", "--volumes", container)


@pytest.fixture(scope="session")
def postgres_server() -> Iterator[PostgresServer]:
    """One empty server per test run. Tests must leave it empty."""
    with start_postgres() as server:
        yield server


@pytest.fixture(scope="session")
def migrated_server() -> Iterator[PostgresServer]:
    """One server per test run with both databases and every login."""
    with start_postgres() as server:
        migrate(server.settings())
        yield server


@pytest.fixture
def auto_send(monkeypatch: pytest.MonkeyPatch) -> None:
    """Automatic sending is off. This keeps the gate for it tested until it is turned on."""
    monkeypatch.setattr(policy, "AUTO_SEND", True)
