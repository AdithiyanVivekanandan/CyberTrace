import hashlib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import psycopg
import pytest
from alembic import command

from cybertrace.db import baseline
from cybertrace.db.alembic_env import MIGRATION_LOCK
from cybertrace.db.errors import MigrationError
from cybertrace.db.logins import Database
from cybertrace.db.migrate import alembic_config, create_database, migrate, upgrade
from tests.conftest import PostgresServer, docker, start_postgres

FILES = {Database.EVIDENCE: "001_evidence_db.sql", Database.CASE: "002_case_db.sql"}
BASELINE = Path(__file__).parents[2] / "db" / "baseline"
CASE_HEAD = "case_0007"


@pytest.fixture
def server() -> Iterator[PostgresServer]:
    with start_postgres() as fresh:
        yield fresh


def dump(server: PostgresServer, database: str) -> str:
    return docker(
        "exec",
        server.container,
        "pg_dump",
        "--username=postgres",
        "--restrict-key=test",
        "--exclude-table=public.alembic_version",
        database,
    )


def recorded_versions(server: PostgresServer, database: Database) -> list[tuple[str]]:
    with server.connect_as_superuser(database) as connection:
        exists = connection.execute("SELECT to_regclass('public.alembic_version')").fetchone()
        if exists == (None,):
            return []
        return connection.execute("SELECT version_num FROM alembic_version").fetchall()


def schema_exists(server: PostgresServer, name: str, database: Database) -> bool:
    with server.connect_as_superuser(database) as connection:
        return connection.execute("SELECT to_regnamespace(%s)", (name,)).fetchone() != (None,)


@pytest.mark.parametrize(
    "order", [(Database.EVIDENCE, Database.CASE), (Database.CASE, Database.EVIDENCE)]
)
def test_either_order_builds_the_same_databases_as_the_raw_files(
    server: PostgresServer, order: tuple[Database, Database]
) -> None:
    settings = server.settings()
    for database in order:
        create_database(settings, database)
        upgrade(settings, database, f"{database.tree}_0001")
    for database, file in FILES.items():
        raw = f"raw_{database}"
        with server.connect_as_superuser() as connection:
            connection.execute(f"CREATE DATABASE {raw}")
        with server.connect_as_superuser(raw) as connection:
            connection.execute((BASELINE / file).read_bytes())
        built = dump(server, database)
        assert "CREATE TABLE" in built
        assert built == dump(server, raw)


def test_migrating_twice_and_rebuilding_one_database_work(server: PostgresServer) -> None:
    settings = server.settings()
    migrate(settings)
    migrate(settings)
    with server.connect_as_superuser() as connection:
        connection.execute("DROP DATABASE case_db")
    migrate(settings)
    assert recorded_versions(server, Database.EVIDENCE) == [("evidence_0004",)]
    assert recorded_versions(server, Database.CASE) == [(CASE_HEAD,)]


def test_failed_migration_leaves_no_schema_and_no_version(
    server: PostgresServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = server.settings()
    create_database(settings, Database.CASE)
    broken = (BASELINE / FILES[Database.CASE]).read_bytes()
    broken = broken.replace(b"\nCOMMIT;", b"\nSELECT 1/0;\nCOMMIT;")
    use_baseline(monkeypatch, tmp_path, broken, hashlib.sha256(broken).hexdigest())
    with pytest.raises(Exception, match="division by zero"):
        upgrade(settings, Database.CASE)
    assert not schema_exists(server, "control", Database.CASE)
    assert recorded_versions(server, Database.CASE) == []

    monkeypatch.undo()
    upgrade(settings, Database.CASE)
    assert recorded_versions(server, Database.CASE) == [(CASE_HEAD,)]


def test_interrupted_migration_is_refused_with_a_way_out(server: PostgresServer) -> None:
    settings = server.settings()
    create_database(settings, Database.EVIDENCE)
    with server.connect_as_superuser(Database.EVIDENCE) as connection:
        connection.execute((BASELINE / FILES[Database.EVIDENCE]).read_bytes())
    with pytest.raises(MigrationError, match="alembic -n evidence stamp evidence_0001"):
        upgrade(settings, Database.EVIDENCE)
    assert recorded_versions(server, Database.EVIDENCE) == []


def test_changed_baseline_file_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use_baseline(monkeypatch, tmp_path, b"SELECT 1;", "0" * 64)
    with pytest.raises(MigrationError, match="does not match"):
        baseline.read_baseline("002_case_db.sql")


def test_revision_one_has_no_downgrade(server: PostgresServer) -> None:
    settings = server.settings()
    create_database(settings, Database.CASE)
    upgrade(settings, Database.CASE)
    with pytest.raises(MigrationError, match="no downgrade"):
        command.downgrade(alembic_config(settings, Database.CASE), "base")
    assert recorded_versions(server, Database.CASE) == [(CASE_HEAD,)]


def use_baseline(monkeypatch: pytest.MonkeyPatch, root: Path, content: bytes, digest: str) -> None:
    folder = root / "db" / "baseline"
    folder.mkdir(parents=True)
    (folder / "002_case_db.sql").write_bytes(content)
    (root / "db" / "baseline.sha256").write_text(f"{digest}  db/baseline/002_case_db.sql\n")
    monkeypatch.setattr(baseline, "ROOT", root)


def test_simultaneous_migrations_take_turns(server: PostgresServer) -> None:
    together = Barrier(3)

    def run() -> None:
        together.wait(timeout=10)
        migrate(server.settings())

    with ThreadPoolExecutor(max_workers=3) as threads:
        for finished in [threads.submit(run) for _ in range(3)]:
            finished.result(timeout=60)
    assert recorded_versions(server, Database.CASE) == [(CASE_HEAD,)]


def test_half_created_database_is_completed(server: PostgresServer) -> None:
    with server.connect_as_superuser() as admin:
        admin.execute("CREATE DATABASE case_db ALLOW_CONNECTIONS false")
        migrate(server.settings())
        public = admin.execute(
            "SELECT count(*) FROM pg_database, aclexplode(datacl) AS entry"
            " WHERE datname IN ('evidence_db', 'case_db') AND entry.grantee = 0"
        ).fetchone()
    assert public == (0,)
    assert recorded_versions(server, Database.CASE) == [(CASE_HEAD,)]


def test_held_lock_stops_a_migration_with_a_clear_message(
    server: PostgresServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("cybertrace.db.migrate.LOCK_TIMEOUT_S", 1)
    monkeypatch.setattr("cybertrace.db.alembic_env.LOCK_TIMEOUT_S", 1)
    settings = server.settings()
    create_database(settings, Database.CASE)
    lock = "SELECT pg_advisory_lock(%s)"
    with server.connect_as_superuser(Database.CASE) as holder:
        holder.execute(lock, (MIGRATION_LOCK,))
        with pytest.raises(MigrationError, match="Another migration has held the lock"):
            upgrade(settings, Database.CASE)
    with server.connect_as_superuser() as holder:
        holder.execute(lock, (MIGRATION_LOCK,))
        with pytest.raises(MigrationError, match="Another migration has held the lock"):
            migrate(settings)
    migrate(settings)


def test_baseline_blocked_by_another_session_gives_up(
    server: PostgresServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("cybertrace.db.alembic_env.LOCK_TIMEOUT_S", 1)
    settings = server.settings()
    create_database(settings, Database.EVIDENCE)
    with server.connect_as_superuser(Database.EVIDENCE) as other, other.transaction():
        other.execute("SET LOCAL idle_in_transaction_session_timeout = '20s'")
        other.execute("CREATE SCHEMA capture")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            upgrade(settings, Database.EVIDENCE)
        raise psycopg.Rollback
    upgrade(settings, Database.EVIDENCE)
    assert recorded_versions(server, Database.EVIDENCE) == [("evidence_0004",)]
