"""What every background process does: load settings, open its pools, and run until stopped."""

import asyncio
import logging
import sys
from collections.abc import Awaitable, Callable, Coroutine, Mapping

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from cybertrace.core.config import DatabaseSettings, Settings, SettingsError
from cybertrace.core.logging import LogEvent, configure_logging
from cybertrace.core.process import run_until_stopped
from cybertrace.db.engines import process_pools
from cybertrace.db.logins import Database

logger = logging.getLogger(__name__)
ERROR_PAUSE_S = 5
Pools = Mapping[Database, AsyncEngine]
Serve = Callable[[Pools], Coroutine[None, None, None]]


class ProcessEvent(LogEvent):
    DATABASE_FAILED = "process.database_failed"


async def repeat(step: Callable[[], Awaitable[float]]) -> None:
    """Run a step forever. Each step returns how long to wait. A lost database is tried again."""
    while True:
        try:
            pause = await step()
        except SQLAlchemyError:
            logger.exception(ProcessEvent.DATABASE_FAILED)
            pause = ERROR_PAUSE_S
        await asyncio.sleep(pause)


def run_service(process: str, prepare: Callable[[DatabaseSettings], Serve]) -> None:
    """prepare reads any further settings, so that a missing one is reported like the others."""
    try:
        settings, databases = Settings.load(), DatabaseSettings.load()
        serve = prepare(databases)
        engines = process_pools(process, databases)
    except SettingsError as error:
        sys.stderr.write(f"{error}\n")
        sys.exit(1)

    async def run() -> None:
        try:
            await serve(engines)
        finally:
            for engine in engines.values():
                await engine.dispose()

    configure_logging(settings.log_level)
    run_until_stopped(run())
