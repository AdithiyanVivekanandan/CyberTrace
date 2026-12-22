"""The only way to open a case_db transaction.

Each helper sets both the user and the case, even when one is empty, and only for its own
transaction. Row-level security reads them. Leaving the block commits; an exception rolls back.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

SET_CONTEXT = text(
    "SELECT set_config('app.user_id', :user_id, true), set_config('app.case_id', :case_id, true)"
)


@asynccontextmanager
async def _transaction(
    engine: AsyncEngine, user_id: UUID | None, case_id: UUID | None
) -> AsyncIterator[AsyncConnection]:
    async with engine.begin() as connection:
        await connection.execute(
            SET_CONTEXT, {"user_id": str(user_id or ""), "case_id": str(case_id or "")}
        )
        yield connection


@asynccontextmanager
async def user_transaction(engine: AsyncEngine, user_id: UUID) -> AsyncIterator[AsyncConnection]:
    """For an investigator's request that is not about one case."""
    async with _transaction(engine, user_id, None) as connection:
        yield connection


@asynccontextmanager
async def case_transaction(
    engine: AsyncEngine, user_id: UUID, case_id: UUID
) -> AsyncIterator[AsyncConnection]:
    """For an investigator's request about one case."""
    async with _transaction(engine, user_id, case_id) as connection:
        yield connection


@asynccontextmanager
async def service_transaction(
    engine: AsyncEngine, case_id: UUID | None = None
) -> AsyncIterator[AsyncConnection]:
    """For a background process, or for the API before it knows the user.

    Without a case it can only use functions such as claim_job.
    """
    async with _transaction(engine, None, case_id) as connection:
        yield connection
