"""The real capture processes, killed and restarted, and the operator's connection check."""

import signal
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import psycopg
import pytest

from tests.conftest import PostgresServer
from tests.integration.capture.conftest import (
    TOKEN,
    WEBHOOK_SECRET,
    FakeTelegram,
    counts,
    post_update,
    stored,
    update,
)
from tests.integration.scene import Scene, add_scene
from tests.processes import environment, running, wait_until


def listening(port: int) -> bool:
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) == 0


def blocked(observer: psycopg.Connection) -> bool:
    """Whether some process waits for a lock that another one holds."""
    return bool(observer.execute("SELECT 1 FROM pg_locks WHERE NOT granted").fetchall())


def free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        return int(listener.getsockname()[1])


def test_a_killed_process_loses_nothing(
    migrated_server: PostgresServer, telegram_scene: Scene, secrets_dir: Path
) -> None:
    """SIGKILL while the evidence transaction is open. The platform then sends it again."""
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    settings = environment(
        migrated_server,
        CYBERTRACE_CAPTURE_PORT=str(port),
        CYBERTRACE_SECRETS_DIR=str(secrets_dir),
    )
    connection_id = telegram_scene.connection_id
    with (
        telegram_scene.evidence_db() as admin,
        telegram_scene.evidence_db() as observer,
        ThreadPoolExecutor(1) as pool,
        admin.transaction(),
    ):
        admin.execute("LOCK TABLE transport.outbox")  # Stops it after the event is inserted.
        with running(settings, "cybertrace.capture") as process:
            wait_until(lambda: listening(port))
            waiting = pool.submit(post_update, url, connection_id, update(1))
            wait_until(lambda: blocked(observer))
            process.send_signal(signal.SIGKILL)
            process.wait(timeout=20)
        with pytest.raises(httpx.HTTPError):
            waiting.result(timeout=20)
    assert counts(telegram_scene) == stored(receipts=0, events=0)
    with running(settings, "cybertrace.capture") as process:
        wait_until(lambda: listening(port))
        assert post_update(url, connection_id, update(1)).status_code == 200
        process.send_signal(signal.SIGTERM)
        output = process.communicate(timeout=20)[0]
    assert counts(telegram_scene) == stored(receipts=1, events=1)
    assert '"capture.delivery"' in output
    assert not [secret for secret in (WEBHOOK_SECRET, "வணக்கம்", "\\u0bb5") if secret in output]


def test_the_polling_process(
    migrated_server: PostgresServer,
    secrets_dir: Path,
    telegram: FakeTelegram,
    telegram_url: str,
) -> None:
    scene = add_scene(migrated_server, "telegram", "polling")
    telegram.updates = [update(1, "planted-text")]
    settings = environment(
        migrated_server,
        CYBERTRACE_TELEGRAM_API_URL=telegram_url,
        CYBERTRACE_SECRETS_DIR=str(secrets_dir),
    )
    with running(settings, "cybertrace.capture.poll", str(scene.connection_id)) as process:
        wait_until(lambda: counts(scene)["events"] and not telegram.updates)
        process.send_signal(signal.SIGTERM)
        output = process.communicate(timeout=20)[0]
        assert process.returncode == 0
    assert counts(scene) == stored(receipts=1, events=1)
    assert '"poll.received"' in output
    assert "planted" not in output


def check(settings: dict[str, str], *arguments: str) -> tuple[int, str]:
    result = subprocess.run(
        [sys.executable, "-m", "cybertrace.admin", "check-connection", *arguments],
        env=settings,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert TOKEN not in result.stdout + result.stderr
    return result.returncode, (result.stdout + result.stderr).strip()


def test_the_operator_checks_a_connection(
    migrated_server: PostgresServer,
    telegram_scene: Scene,
    secrets_dir: Path,
    telegram: FakeTelegram,
    telegram_url: str,
) -> None:
    settings = environment(
        migrated_server,
        POSTGRES_PASSWORD=migrated_server.superuser_password,
        CYBERTRACE_TELEGRAM_API_URL=telegram_url,
        CYBERTRACE_SECRETS_DIR=str(secrets_dir),
    )
    connection = str(telegram_scene.connection_id)
    webhook = f"--webhook-url=https://capture.example/hooks/{connection}"
    with telegram_scene.case_db() as admin:
        # The account in the database is not the bot that the token belongs to.
        assert check(settings, connection, webhook) == (
            1,
            "The connection does not work: OTHER_ACCOUNT",
        )
        assert [method for method, _ in telegram.calls] == ["getMe"]
        admin.execute(
            "UPDATE channel.connections SET account_ref = '@test_bot' WHERE connection_id = %s",
            (telegram_scene.connection_id,),
        )
        assert check(settings, connection, webhook) == (0, "Checked.")
        method, parameters = telegram.calls[-1]
        assert (method, parameters["secret_token"]) == ("setWebhook", WEBHOOK_SECRET)
        rows = admin.execute(
            "SELECT c.auth_state, c.verified_live_at, c.last_error, r.kind, r.result"
            " FROM channel.connections c JOIN channel.verification_runs r USING (connection_id)"
            " WHERE connection_id = %s ORDER BY r.run_at",
            (telegram_scene.connection_id,),
        ).fetchall()
        assert rows == [
            ("CONNECTED", None, None, "identity", "fail"),
            ("CONNECTED", None, None, "identity", "pass"),
        ]
    settings["CYBERTRACE_SECRETS_DIR"] = "/nowhere"
    assert check(settings, connection) == (1, "The connection does not work: NO_TOKEN")
    with telegram_scene.case_db() as admin:
        admin.execute(
            "UPDATE channel.connections SET auth_state = 'DISCONNECTED' WHERE connection_id = %s",
            (telegram_scene.connection_id,),
        )
        assert check(settings, connection) == (
            1,
            "This connection was disconnected. Add a new one.",
        )
        state = admin.execute(
            "SELECT auth_state FROM channel.connections WHERE connection_id = %s",
            (telegram_scene.connection_id,),
        ).fetchone()
    assert state == ("DISCONNECTED",)
