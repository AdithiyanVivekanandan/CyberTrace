"""Marks abandoned sends UNKNOWN and ends expired engagements. Run: make reconciler"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from cybertrace.core.config import DatabaseSettings
from cybertrace.db.logins import Database
from cybertrace.db.transactions import service_transaction
from cybertrace.runtime import Pools, Serve, repeat, run_service

EVERY_S = 15.0


async def reconcile(case_db: AsyncEngine) -> None:
    """Each in its own short transaction, so that one cannot hold back the other."""
    for statement in (
        "SELECT chat.reap_abandoned_dispatches()",
        "SELECT control.expire_engagements()",
    ):
        async with service_transaction(case_db) as connection:
            await connection.execute(text(statement))


def prepare(databases: DatabaseSettings) -> Serve:
    async def serve(engines: Pools) -> None:
        async def work() -> float:
            await reconcile(engines[Database.CASE])
            return EVERY_S

        await repeat(work)

    return serve


if __name__ == "__main__":
    run_service("reconciler", prepare)
