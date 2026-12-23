"""LangGraph's own tables, in the schema workflow, with a small autocommit pool of its own."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from cybertrace.core.config import DatabaseSettings
from cybertrace.db.logins import LOGINS, Database

SEARCH_PATH = "-c search_path=workflow"
WORKER = next(x for x in LOGINS if x.process == "worker" and x.database == Database.CASE)


def create_tables(settings: DatabaseSettings) -> None:
    """Run by the migrate job. The tables belong to ct_worker, so no grant is needed."""
    host, port = settings.address(Database.CASE)
    with psycopg.Connection[DictRow].connect(
        host=host,
        port=port,
        user="postgres",
        password=settings.passwords(["postgres_password"])["postgres_password"],
        dbname=Database.CASE,
        connect_timeout=5,
        options=f"{SEARCH_PATH} -c role=ct_worker",
        autocommit=True,
        row_factory=dict_row,
    ) as connection:
        PostgresSaver(connection).setup()


@asynccontextmanager
async def open_checkpointer(settings: DatabaseSettings) -> AsyncIterator[AsyncPostgresSaver]:
    host, port = settings.address(Database.CASE)
    password = settings.passwords([WORKER.password_setting])[WORKER.password_setting]
    options = {
        "host": host,
        "port": port,
        "user": WORKER.name,
        "password": password,
        "dbname": Database.CASE,
        "connect_timeout": 5,
        "options": SEARCH_PATH,
        "autocommit": True,
        "prepare_threshold": 0,
        "row_factory": dict_row,
    }
    pool: AsyncConnectionPool[psycopg.AsyncConnection[DictRow]] = AsyncConnectionPool(
        kwargs=options, min_size=1, max_size=2, open=False, timeout=10
    )
    await pool.open()
    try:
        yield AsyncPostgresSaver(pool)
    finally:
        await pool.close()
