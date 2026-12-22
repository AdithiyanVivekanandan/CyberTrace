import asyncio
from uuid import UUID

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
