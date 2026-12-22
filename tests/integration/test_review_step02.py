import asyncio
import time
from contextlib import suppress
from uuid import UUID

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from cybertrace.db.bootstrap import set_up_logins
from cybertrace.db.engines import process_pools
from cybertrace.db.errors import LoginError
from cybertrace.db.logins import LOGINS, Database
from cybertrace.db.migrate import create_database, migrate, upgrade
from cybertrace.db.transactions import user_transaction
from tests.conftest import PostgresServer, start_postgres


def test_case_database_is_private_before_baseline_installation() -> None:
    with start_postgres() as server:
        settings = server.settings()
        create_database(settings, Database.EVIDENCE)
        upgrade(settings, Database.EVIDENCE)
        passwords = settings.passwords([login.password_setting for login in LOGINS])
        with server.connect_as_superuser(Database.EVIDENCE) as evidence:
            set_up_logins(evidence, Database.EVIDENCE, passwords)

        create_database(settings, Database.CASE)
        with server.connect_as_superuser() as admin:
            row = admin.execute(
                "SELECT datallowconn AND has_database_privilege('evidence_relay', oid, 'CONNECT') "
                "FROM pg_database WHERE datname = 'case_db'"
            ).fetchone()
        assert row == (False,)


def test_database_diagnostic_omits_bound_input(migrated_server: PostgresServer) -> None:
    async def run() -> str:
        pools = process_pools("api", migrated_server.settings())
        try:
            with pytest.raises(DBAPIError) as caught:
                async with user_transaction(pools[Database.CASE], UUID(int=1)) as connection:
                    await connection.execute(
                        text("SELECT CAST(:value AS integer)"), {"value": "fixture-private-text"}
                    )
            return str(caught.value)
        finally:
            for engine in pools.values():
                await engine.dispose()

    assert "fixture-private-text" not in asyncio.run(run())


def test_rebootstrap_checks_explicit_database_connect_grants() -> None:
    with start_postgres() as server:
        settings = server.settings()
        migrate(settings)
        with server.connect_as_superuser() as admin:
            # Model an old explicit ACL. Inspect the catalog only.
            admin.execute("GRANT CONNECT ON DATABASE evidence_db TO case_api")
            try:
                migrate(settings)
            except LoginError as error:
                if "case_api" not in str(error):
                    raise
                return
            row = admin.execute(
                "SELECT has_database_privilege('case_api', 'evidence_db', 'CONNECT')"
            ).fetchone()
        assert row == (False,)


def test_new_case_logins_are_checked_against_existing_evidence_grants() -> None:
    with start_postgres() as server:
        settings = server.settings()
        create_database(settings, Database.EVIDENCE)
        upgrade(settings, Database.EVIDENCE)
        with server.connect_as_superuser() as admin:
            # A restored evidence database can contain a group ACL before case logins exist.
            admin.execute("GRANT CONNECT ON DATABASE evidence_db TO ct_relay")
            # Refusing setup is also valid if the new login remains unavailable.
            with suppress(LoginError):
                migrate(settings)
            exposed = admin.execute(
                "SELECT rolname FROM pg_roles WHERE rolname = 'case_relay' AND rolcanlogin "
                "AND has_database_privilege(oid, 'evidence_db', 'CONNECT')"
            ).fetchall()
        assert exposed == []


def test_reportable_database_error_fields_omit_bound_input(migrated_server: PostgresServer) -> None:
    marker = "synthetic-input-for-diagnostic"

    async def run() -> tuple[object, str | None]:
        pools = process_pools("api", migrated_server.settings())
        try:
            with pytest.raises(DBAPIError) as caught:
                async with user_transaction(pools[Database.CASE], UUID(int=1)) as connection:
                    await connection.execute(text("SELECT CAST(:v AS integer)"), {"v": marker})
            error = caught.value
            assert isinstance(error.orig, psycopg.Error)
            assert error.orig.sqlstate == "22P02"
            return error.params, error.orig.diag.message_primary
        finally:
            for engine in pools.values():
                await engine.dispose()

    params, diagnostic = asyncio.run(run())
    assert marker not in repr((params, diagnostic))


def test_committed_cross_database_revocation_closes_idle_session() -> None:
    with start_postgres() as server, server.connect_as_superuser() as admin:
        settings = server.settings()
        migrate(settings)
        admin.execute("GRANT CONNECT ON DATABASE case_db TO evidence_api")
        with psycopg.connect(
            host="127.0.0.1",
            port=server.port,
            dbname="case_db",
            user="evidence_api",
            password="fake-evidence_api",  # noqa: S106 - disposable fixture
            connect_timeout=5,
            autocommit=True,
        ) as idle:
            pid = idle.info.backend_pid
            # Stop at the completed evidence phase. No case data is queried.
            with server.connect_as_superuser(Database.EVIDENCE) as evidence:
                passwords = settings.passwords([login.password_setting for login in LOGINS])
                set_up_logins(evidence, Database.EVIDENCE, passwords)
            assert admin.execute(
                "SELECT has_database_privilege('evidence_api', 'case_db', 'CONNECT')"
            ).fetchone() == (False,)
            deadline = time.monotonic() + 3
            while admin.execute("SELECT 1 FROM pg_stat_activity WHERE pid = %s", (pid,)).fetchone():
                assert time.monotonic() < deadline, "revoked session still connected"
