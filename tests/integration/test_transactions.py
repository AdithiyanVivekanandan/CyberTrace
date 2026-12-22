"""Isolation through real pools and the real runtime logins."""

import asyncio
import time
import traceback
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from dataclasses import replace
from uuid import UUID, uuid4

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from cybertrace.db.engines import create_pool, process_pools
from cybertrace.db.logins import LOGINS, Database
from cybertrace.db.transactions import case_transaction, service_transaction, user_transaction
from tests.conftest import PostgresServer

ANN, BEN = uuid4(), uuid4()
ANN_CASE, BEN_CASE = uuid4(), uuid4()
ROUNDS = 60
PLANTED = "planted-value"  # A constant, so tracebacks do not quote it from this file.


@pytest.fixture(scope="module")
def cases(migrated_server: PostgresServer) -> PostgresServer:
    tenant = uuid4()
    with migrated_server.connect_as_superuser("case_db") as connection:
        connection.execute(
            "INSERT INTO control.tenants (tenant_id, name) VALUES (%s, 'isolation')", (tenant,)
        )
        for user, name in ((ANN, "ann"), (BEN, "ben")):
            connection.execute(
                "INSERT INTO control.users"
                " (user_id, tenant_id, email, display_name, password_hash, role)"
                " VALUES (%s, %s, %s, %s, 'fake', 'investigator')",
                (user, tenant, f"{name}@example.invalid", name),
            )

    async def create_cases() -> None:
        async with pool(migrated_server, "case_api") as engine:
            for user, case in ((ANN, ANN_CASE), (BEN, BEN_CASE)):
                async with user_transaction(engine, user) as connection:
                    await connection.execute(
                        text("SELECT control.create_case(:case, :ref, 'test', NULL, NULL, NULL)"),
                        {"case": case, "ref": f"REF-{case}"},
                    )

    asyncio.run(create_cases())
    return migrated_server


@asynccontextmanager
async def pool(server: PostgresServer, name: str, pool_size: int = 2) -> AsyncIterator[AsyncEngine]:
    login = next(login for login in LOGINS if login.name == name)
    engine = create_pool(replace(login, pool_size=pool_size), server.settings())
    try:
        yield engine
    finally:
        await engine.dispose()


async def visible(connection: AsyncConnection) -> tuple[set[UUID], set[UUID]]:
    """Cases the user belongs to, and cases whose rows are readable in this transaction."""
    cases = await connection.execute(text("SELECT case_id FROM control.cases"))
    journal = await connection.execute(text("SELECT case_id FROM audit.journal"))
    return set(cases.scalars()), set(journal.scalars())


async def normal(engine: AsyncEngine, user: UUID, own: UUID, other: UUID) -> None:
    async with case_transaction(engine, user, own) as connection:
        assert await visible(connection) == ({own}, {own})


async def wrong_case(engine: AsyncEngine, user: UUID, own: UUID, other: UUID) -> None:
    async with case_transaction(engine, user, other) as connection:
        assert await visible(connection) == ({own}, set())


async def no_context(engine: AsyncEngine, user: UUID, own: UUID, other: UUID) -> None:
    async with engine.begin() as connection:
        assert await visible(connection) == (set(), set())


async def database_error(engine: AsyncEngine, user: UUID, own: UUID, other: UUID) -> None:
    with pytest.raises(DBAPIError):
        async with case_transaction(engine, user, own) as connection:
            await connection.execute(text("SELECT 1/0"))


async def application_error(engine: AsyncEngine, user: UUID, own: UUID, other: UUID) -> None:
    async def failing_request() -> None:
        async with case_transaction(engine, user, own) as connection:
            assert await visible(connection) == ({own}, {own})
            raise LookupError

    with pytest.raises(LookupError):
        await failing_request()


async def cancelled(engine: AsyncEngine, user: UUID, own: UUID, other: UUID) -> None:
    querying = asyncio.Event()

    async def slow_request() -> None:
        async with case_transaction(engine, user, own) as connection:
            querying.set()
            await connection.execute(text("SELECT pg_sleep(4)"))

    task = asyncio.create_task(slow_request())
    await querying.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


def test_it13_concurrent_requests_never_see_each_others_rows(cases: PostgresServer) -> None:
    kinds = [normal, wrong_case, no_context, database_error, application_error, cancelled]

    async def run() -> None:
        async with pool(cases, "case_api") as engine:
            requests: list[Coroutine[None, None, None]] = [
                kind(engine, *identity)
                for _ in range(ROUNDS)
                for kind in kinds
                for identity in ((ANN, ANN_CASE, BEN_CASE), (BEN, BEN_CASE, ANN_CASE))
            ]
            limit = asyncio.Semaphore(20)

            async def limited(request: Coroutine[None, None, None]) -> None:
                async with limit:
                    await request

            async with asyncio.TaskGroup() as group:
                for request in requests:
                    group.create_task(limited(request))

    asyncio.run(run())


def test_user_transaction_has_no_case(cases: PostgresServer) -> None:
    async def run() -> tuple[set[UUID], set[UUID]]:
        async with pool(cases, "case_api") as engine, user_transaction(engine, ANN) as connection:
            return await visible(connection)

    assert asyncio.run(run()) == ({ANN_CASE}, set())


def test_service_sees_only_the_case_it_names(cases: PostgresServer) -> None:
    async def run() -> list[set[UUID]]:
        seen = []
        async with pool(cases, "case_worker") as engine:
            for case in (ANN_CASE, None, BEN_CASE):
                async with service_transaction(engine, case) as connection:
                    seen.append((await visible(connection))[1])
        return seen

    assert asyncio.run(run()) == [{ANN_CASE}, set(), {BEN_CASE}]


def test_error_rolls_the_whole_transaction_back(cases: PostgresServer) -> None:
    case = uuid4()

    async def create_then_fail(engine: AsyncEngine) -> None:
        async with user_transaction(engine, ANN) as connection:
            await connection.execute(
                text("SELECT control.create_case(:case, :ref, 'x', NULL, NULL, NULL)"),
                {"case": case, "ref": f"REF-{case}"},
            )
            assert case in (await visible(connection))[0]
            raise LookupError

    async def run() -> set[UUID]:
        async with pool(cases, "case_api") as engine:
            with pytest.raises(LookupError):
                await create_then_fail(engine)
            async with user_transaction(engine, ANN) as connection:
                return (await visible(connection))[0]

    assert case not in asyncio.run(run())


def test_pool_recovers_after_the_server_ends_an_idle_transaction(cases: PostgresServer) -> None:
    async def idle_too_long(engine: AsyncEngine) -> None:
        async with case_transaction(engine, ANN, ANN_CASE) as connection:
            await connection.execute(text("SET LOCAL idle_in_transaction_session_timeout = '50ms'"))
            backend = await connection.scalar(text("SELECT pg_backend_pid()"))
            await asyncio.to_thread(wait_until_gone, cases, backend)
            await connection.execute(text("SELECT 1"))

    async def run() -> set[UUID]:
        async with pool(cases, "case_api", pool_size=1) as engine:
            with pytest.raises(DBAPIError):
                await idle_too_long(engine)
            async with case_transaction(engine, ANN, ANN_CASE) as connection:
                return (await visible(connection))[1]

    assert asyncio.run(run()) == {ANN_CASE}


def wait_until_gone(server: PostgresServer, backend: int) -> None:
    deadline = time.monotonic() + 10
    query = "SELECT 1 FROM pg_stat_activity WHERE pid = %s"
    with server.connect_as_superuser() as connection:
        while connection.execute(query, (backend,)).fetchone():
            assert time.monotonic() < deadline, "the server did not end the idle transaction"
            time.sleep(0.02)


@pytest.mark.parametrize(
    ("statement", "sqlstate"),
    [
        ("SELECT CAST(:value AS integer)", "22P02"),
        ("SELECT CAST(:value AS uuid)", "22P02"),
        ("INSERT INTO control.tenants (name) VALUES (:value)", "42501"),
    ],
)
def test_errors_keep_the_sqlstate_but_no_input(
    cases: PostgresServer, statement: str, sqlstate: str
) -> None:
    async def run(helper: bool) -> DBAPIError:
        async with pool(cases, "case_api") as engine:
            context = user_transaction(engine, ANN) if helper else engine.begin()
            with pytest.raises(DBAPIError) as caught:
                async with context as connection:
                    await connection.execute(text(statement), {"value": PLANTED})
            return caught.value

    for helper in (True, False):
        error = asyncio.run(run(helper))
        assert_no_input(error)
        assert getattr(error.orig, "sqlstate", None) == sqlstate
        assert sqlstate in str(error)


@pytest.mark.parametrize("value", [f"{PLANTED} \ud83d", f"{PLANTED} \x00"])
def test_text_the_driver_cannot_send_stays_out_of_the_error(
    cases: PostgresServer, value: str
) -> None:
    async def run() -> Exception:
        async with pool(cases, "case_api") as engine:
            with pytest.raises((UnicodeEncodeError, DBAPIError)) as caught:
                async with user_transaction(engine, ANN) as connection:
                    await connection.execute(text("SELECT CAST(:value AS text)"), {"value": value})
            return caught.value

    assert_no_input(asyncio.run(run()))


def test_constraint_name_reaches_the_caller_without_the_row(cases: PostgresServer) -> None:
    async def run() -> DBAPIError:
        async with pool(cases, "case_api") as engine:
            with pytest.raises(DBAPIError) as caught:
                async with user_transaction(engine, ANN) as connection:
                    await connection.execute(
                        text("SELECT control.create_case(:case, :ref, :title, NULL, NULL, NULL)"),
                        {"case": ANN_CASE, "ref": PLANTED, "title": PLANTED},
                    )
            return caught.value

    error = asyncio.run(run())
    assert isinstance(error.orig, psycopg.errors.UniqueViolation)
    assert error.orig.diag.constraint_name == "cases_pkey"
    assert_no_input(error)


def assert_no_input(error: BaseException) -> None:
    """Check the text, every attribute, and every chained error."""
    assert PLANTED not in "".join(traceback.format_exception(error))
    chain: BaseException | None = error
    while chain:
        assert PLANTED not in repr(vars(chain))
        assert PLANTED not in repr(getattr(chain, "object", None))
        if isinstance(chain, psycopg.Error):
            fields = [name for name in dir(chain.diag) if not name.startswith("_")]
            assert PLANTED not in repr([getattr(chain.diag, name) for name in fields])
            assert chain.pgresult is None
        chain = chain.__cause__ or chain.__context__


def test_custom_sqlstate_reaches_the_caller(cases: PostgresServer) -> None:
    async def run() -> DBAPIError:
        async with pool(cases, "case_api") as engine:
            with pytest.raises(DBAPIError) as caught:
                async with user_transaction(engine, BEN) as connection:
                    await connection.execute(
                        text("SELECT control.grant_membership(:case, :user, 'member')"),
                        {"case": ANN_CASE, "user": BEN},
                    )
            return caught.value

    assert getattr(asyncio.run(run()).orig, "sqlstate", None) == "CT403"


def test_each_process_gets_only_its_own_pools(migrated_server: PostgresServer) -> None:
    async def run() -> dict[str, dict[Database, str | None]]:
        users: dict[str, dict[Database, str | None]] = {}
        for process in ("api", "seal", "reconciler"):
            pools = process_pools(process, migrated_server.settings())
            users[process] = {database: engine.url.username for database, engine in pools.items()}
            for engine in pools.values():
                async with engine.connect() as connection:
                    await connection.execute(text("SELECT 1"))
                await engine.dispose()
        return users

    assert asyncio.run(run()) == {
        "api": {Database.EVIDENCE: "evidence_api", Database.CASE: "case_api"},
        "seal": {Database.EVIDENCE: "evidence_seal"},
        "reconciler": {Database.CASE: "case_reconciler"},
    }


def test_wrong_password_is_refused(migrated_server: PostgresServer) -> None:
    with pytest.raises(psycopg.OperationalError, match="password authentication failed"):
        psycopg.connect(
            host="127.0.0.1",
            port=migrated_server.port,
            user="case_api",
            password="fake-wrong",  # noqa: S106 - a wrong password is the point
            dbname="case_db",
            connect_timeout=5,
        )
