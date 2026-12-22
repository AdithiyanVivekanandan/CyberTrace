"""Runs the real API and admin commands as separate processes."""

import json
import os
import pty
import signal
import socket
import subprocess
import sys
import time
from uuid import uuid4

import httpx
import pytest

from cybertrace.core.passwords import verify
from cybertrace.db.logins import LOGINS, Database
from tests.conftest import PostgresServer
from tests.integration.api.conftest import ORIGIN, PASSWORD


def environment(server: PostgresServer, **extra: str) -> dict[str, str]:
    passwords = {f"CYBERTRACE_{x.password_setting.upper()}": f"fake-{x.name}" for x in LOGINS}
    return {
        "PATH": os.environ["PATH"],
        "POSTGRES_PORT": str(server.port),
        "CYBERTRACE_ENVIRONMENT": "dev",
        "CYBERTRACE_ALLOWED_ORIGINS": f"{ORIGIN}, http://localhost:5173",
        **passwords,
        **extra,
    }


def run_admin(
    server: PostgresServer, *arguments: str, typed: list[str] | None = None
) -> tuple[int, str]:
    """Run the admin command, typing into its terminal if lines are given."""
    command = [sys.executable, "-m", "cybertrace.admin", *arguments]
    env = environment(server, POSTGRES_PASSWORD=server.superuser_password)
    if typed is None:
        result = subprocess.run(
            command,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            start_new_session=True,
        )
        return result.returncode, result.stdout + result.stderr
    pid, terminal = pty.fork()
    if pid == 0:
        os.execve(sys.executable, command, env)  # noqa: S606 - a fixed command
    output = b""
    for line in [*typed, None]:
        try:
            while part := os.read(terminal, 1024):
                output += part
                if line is not None and output.endswith(b": "):
                    os.write(terminal, f"{line}\n".encode())
                    break
        except OSError:  # The other end of the terminal is closed.
            break
    os.close(terminal)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), output.decode()


@pytest.fixture(scope="session")
def tenant(migrated_server: PostgresServer) -> str:
    name = f"Tenant {uuid4()}"
    assert run_admin(migrated_server, "create-tenant", name) == (0, "Created.\n")
    return name


def user_options(tenant: str, email: str) -> list[str]:
    options = ["create-user", "--tenant", tenant, "--email", email]
    return [*options, "--name", "Asha", "--role", "investigator"]


def test_admin_creates_a_user_whose_password_is_typed_and_hashed(
    migrated_server: PostgresServer, tenant: str
) -> None:
    email = f"Asha-{uuid4()}@Example.com"
    options = user_options(tenant, email)
    status, output = run_admin(migrated_server, *options, typed=[PASSWORD, PASSWORD])
    assert status == 0, output
    assert PASSWORD not in output
    with migrated_server.connect_as_superuser(Database.CASE) as admin:
        row = admin.execute(
            "SELECT password_hash FROM control.users WHERE email = %s", (email.lower(),)
        ).fetchone()
    assert row is not None
    assert row[0].startswith("$argon2id$")
    assert verify(row[0], PASSWORD)
    status, output = run_admin(migrated_server, *options, typed=[PASSWORD, PASSWORD])
    assert status == 1
    assert "exists already" in output


@pytest.mark.parametrize(
    ("typed", "message"),
    [
        ([PASSWORD, "something else"], "different"),
        (["short", "short"], "12 to 200 characters"),
        (None, "Run this in a terminal"),
    ],
)
def test_admin_refuses_a_bad_password(
    migrated_server: PostgresServer, tenant: str, typed: list[str] | None, message: str
) -> None:
    options = user_options(tenant, f"{uuid4()}@example.com")
    status, output = run_admin(migrated_server, *options, typed=typed)
    assert status == 1
    assert message in output
    assert "Traceback" not in output


def test_admin_refuses_other_mistakes(migrated_server: PostgresServer, tenant: str) -> None:
    for options, message in [
        (["create-tenant", tenant], "exists already"),
        (["create-tenant", " "], "needs a name"),
        (user_options("No such tenant", "a@example.com"), "no tenant"),
        (user_options(tenant, "not an email"), "not an email"),
    ]:
        status, output = run_admin(migrated_server, *options)
        assert status == 1
        assert message in output
        assert "Traceback" not in output
    # There is no option that takes a password.
    assert run_admin(migrated_server, *user_options(tenant, "a@b"), "--password", "x")[0] == 2


def test_api_process_serves_logs_safely_and_stops(migrated_server: PostgresServer) -> None:
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "cybertrace.api"],
        env=environment(migrated_server, CYBERTRACE_API_PORT=str(port)),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10) as client:
            deadline = time.monotonic() + 20
            while True:
                try:
                    assert client.get("/ready").status_code == 200
                    break
                except httpx.ConnectError:
                    assert process.poll() is None
                    assert time.monotonic() < deadline
                    time.sleep(0.05)
            body = {"email": "planted-value@example.com", "password": "planted-value"}
            headers = {"Origin": "http://localhost:5173"}
            answer = client.post("/v1/auth/login?q=planted-value", json=body, headers=headers)
            assert answer.status_code == 401
            assert "server" not in answer.headers
    finally:
        process.send_signal(signal.SIGTERM)
        output, errors = process.communicate(timeout=20)
    assert "planted-value" not in output + errors
    lines = [json.loads(line) for line in output.splitlines()]
    handled = [line for line in lines if line["event"] == "api.request"]
    assert [line["status_code"] for line in handled] == [200, 401]
    assert handled[1]["request_id"] == answer.headers["x-request-id"]
    assert errors == ""


def test_api_does_not_start_without_its_settings(migrated_server: PostgresServer) -> None:
    for origins in ("", "*", "https://ui.example/path"):
        result = subprocess.run(
            [sys.executable, "-m", "cybertrace.api"],
            env=environment(migrated_server, CYBERTRACE_ALLOWED_ORIGINS=origins),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert result.returncode == 1
        assert result.stderr.startswith("Cannot start. CYBERTRACE_ALLOWED_ORIGINS: ")
