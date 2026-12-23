"""Step 20 (IT10): tampering with sealed evidence is reported, and a backup restores cleanly."""

import asyncio
import subprocess
from collections.abc import Awaitable, Callable, Iterator, Mapping
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from cybertrace.db.engines import process_pools
from cybertrace.db.logins import Database
from cybertrace.db.migrate import migrate
from cybertrace.relay.service import Relay
from cybertrace.seal import checkpoint, service
from tests.conftest import PostgresServer, start_postgres
from tests.integration.evidence import add_event, relay_all, with_engines
from tests.integration.scene import Scene, add_scene

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def scene() -> Iterator[Scene]:
    """A server of its own: these tests damage evidence."""
    with start_postgres() as server:
        migrate(server.settings())
        made = add_scene(server)
        for message in ["first", "second", "third"]:
            add_event(made, message)
        yield made


def on_seal[Result](
    server: PostgresServer, work: Callable[[AsyncEngine], Awaitable[Result]]
) -> Result:
    async def run() -> Result:
        engine = process_pools("seal", server.settings())[Database.EVIDENCE]
        try:
            return await work(engine)
        finally:
            await engine.dispose()

    return asyncio.run(run())


def seal_all(server: PostgresServer, directory: Path) -> int:
    async def work(engine: AsyncEngine) -> int:
        # Two sealers at once must not fork the chain or seal anything twice.
        first, second = await asyncio.gather(service.seal(engine), service.seal(engine))
        await asyncio.gather(service.advance(engine, directory), service.advance(engine, directory))
        return first + second

    return on_seal(server, work)


def problems(server: PostgresServer, directory: Path) -> set[str]:
    async def work(engine: AsyncEngine) -> set[str]:
        return {found.problem for found in await service.verify(engine, directory)}

    return on_seal(server, work)


def sweep_and_relay(server: PostgresServer) -> None:
    async def run(engines: Mapping[Database, AsyncEngine]) -> None:
        await Relay(engines).sweep()

    with_engines(server, "relay", run)
    relay_all(server)


def tamper(server: PostgresServer, statement: str) -> None:
    """Only the superuser, with the triggers off, can change evidence at all."""
    with server.connect_as_superuser("evidence_db") as admin:
        admin.execute("SET session_replication_role = replica")
        admin.execute(statement.encode())


@pytest.mark.parametrize(
    ("statement", "found"),
    [
        (
            "UPDATE capture.events SET canonical_text = 'changed', text_sha256 = sha256('changed')"
            " WHERE capture_seq = (SELECT min(capture_seq) FROM capture.events)",
            "record_changed",
        ),
        (
            "DELETE FROM capture.manifest WHERE entry_seq ="
            " (SELECT min(entry_seq) + 1 FROM capture.manifest)",
            "broken_link",
        ),
        (
            "DELETE FROM capture.manifest WHERE entry_seq ="
            " (SELECT max(entry_seq) FROM capture.manifest)",
            "checkpoint_mismatch",
        ),
        (
            "WITH moved AS (DELETE FROM capture.manifest WHERE entry_seq ="
            " (SELECT min(entry_seq) FROM capture.manifest) RETURNING *)"
            " INSERT INTO capture.manifest OVERRIDING SYSTEM VALUE"
            " SELECT 1000000, item_kind, item_id, entry_payload, prev_hash, entry_hash, sealed_at"
            " FROM moved",
            "bad_genesis",
        ),
    ],
    ids=["changed", "removed", "truncated", "reordered"],
)
def test_tampering_is_reported(scene: Scene, tmp_path: Path, statement: str, found: str) -> None:
    assert seal_all(scene.server, tmp_path) == 6  # Three receipts and three events.
    assert problems(scene.server, tmp_path) == set()

    tamper(scene.server, statement)

    assert found in problems(scene.server, tmp_path)


def test_the_checkpoint_never_moves_past_a_changed_chain(scene: Scene, tmp_path: Path) -> None:
    seal_all(scene.server, tmp_path)
    kept = checkpoint.read(tmp_path)
    tamper(
        scene.server,
        "DELETE FROM capture.manifest WHERE entry_seq ="
        " (SELECT max(entry_seq) FROM capture.manifest)",
    )

    add_event(scene, "fourth")
    seal_all(scene.server, tmp_path)

    assert checkpoint.read(tmp_path) == kept
    assert "checkpoint_mismatch" in problems(scene.server, tmp_path)


def test_a_backup_restores_into_a_clean_server(scene: Scene, tmp_path: Path) -> None:
    disk = tmp_path / "checkpoints"
    disk.mkdir()
    # The sweep leaves new events alone, so make these old before they are sealed.
    tamper(scene.server, "UPDATE capture.events SET captured_at = now() - interval '1 hour'")
    seal_all(scene.server, disk)

    def script(name: str, *arguments: str) -> str:
        command = [str(ROOT / "scripts" / name), *arguments]
        result = subprocess.run(command, capture_output=True, text=True, timeout=300, check=False)
        assert result.returncode == 0, result.stderr
        return result.stdout.strip()

    # The gap of two dumps: evidence_db says delivered, and case_db has not got the events.
    with scene.server.connect_as_superuser("evidence_db") as admin:
        admin.execute("UPDATE transport.outbox SET state = 'delivered', delivered_at = now()")

    backup = script(
        "backup.sh",
        scene.server.container,
        str(tmp_path / "backups"),
        str(disk / "checkpoint.json"),
    )

    with start_postgres() as clean:
        script("restore.sh", clean.container, backup)
        # The restored server keeps the old superuser password, as the runbook says.
        restored = PostgresServer(clean.port, scene.server.superuser_password, clean.container)
        assert problems(restored, Path(backup)) == set()
        sweep_and_relay(restored)
        sweep_and_relay(restored)  # A second time changes nothing.
        with restored.connect_as_superuser("case_db") as admin:
            count = "SELECT count(*), count(DISTINCT event_id) FROM work.inbox"
            assert admin.execute(count).fetchone() == (3, 3)
