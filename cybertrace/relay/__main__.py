"""Runs the relay and its sweep. Any number may run at once. Run: make relay"""

import asyncio
import logging
import sys
from collections.abc import Awaitable, Callable

from sqlalchemy.exc import SQLAlchemyError

from cybertrace.core.config import DatabaseSettings, Settings, SettingsError
from cybertrace.core.logging import LogEvent, configure_logging
from cybertrace.core.process import run_until_stopped
from cybertrace.db.engines import process_pools
from cybertrace.relay.service import Relay

logger = logging.getLogger(__name__)
IDLE_S = 0.5
SWEEP_S = 60
ERROR_PAUSE_S = 5


class LoopEvent(LogEvent):
    DATABASE_FAILED = "relay.database_failed"


async def repeat(step: Callable[[], Awaitable[float]]) -> None:
    """Run a step forever. Each step returns how long to wait. A lost database is tried again."""
    while True:
        try:
            pause = await step()
        except SQLAlchemyError:
            logger.exception(LoopEvent.DATABASE_FAILED)
            pause = ERROR_PAUSE_S
        await asyncio.sleep(pause)


async def run(databases: DatabaseSettings) -> None:
    engines = process_pools("relay", databases)
    relay = Relay(engines)

    async def deliver() -> float:
        return 0 if await relay.run_once() else IDLE_S

    async def sweep() -> float:
        await relay.sweep()
        await relay.alert_late_events()
        return SWEEP_S

    try:
        await asyncio.gather(repeat(deliver), repeat(sweep))
    finally:
        for engine in engines.values():
            await engine.dispose()


def main() -> None:
    try:
        settings, databases = Settings.load(), DatabaseSettings.load()
        work = run(databases)
    except SettingsError as error:
        sys.stderr.write(f"{error}\n")
        sys.exit(1)
    configure_logging(settings.log_level)
    run_until_stopped(work)


if __name__ == "__main__":
    main()
