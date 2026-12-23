"""Seals evidence, or checks it. Run: make seal, or make verify."""

import asyncio
import sys

from cybertrace.core.config import DatabaseSettings, SealSettings, SettingsError
from cybertrace.db.engines import process_pools
from cybertrace.db.logins import Database
from cybertrace.runtime import Pools, Serve, repeat, run_service
from cybertrace.seal import service

IDLE_S = 5


def prepare(_: DatabaseSettings) -> Serve:
    directory = SealSettings.load().checkpoint_dir

    async def serve(engines: Pools) -> None:
        engine = engines[Database.EVIDENCE]

        async def step() -> float:
            sealed = await service.seal(engine)
            await service.advance(engine, directory)
            return 0 if sealed == service.BATCH else IDLE_S

        await repeat(step)

    return serve


async def verify() -> int:
    """Print every problem. Exit code 1 if there is one."""
    directory = SealSettings.load().checkpoint_dir
    engine = process_pools("seal", DatabaseSettings.load())[Database.EVIDENCE]
    try:
        problems = await service.verify(engine, directory)
    finally:
        await engine.dispose()
    for found in problems:
        sys.stdout.write(
            f"{found.problem} entry={found.entry_seq} kind={found.item_kind} id={found.item_id}\n"
        )
    sys.stdout.write(f"{len(problems)} problem(s)\n")
    return 1 if problems else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["verify"]:
        try:
            sys.exit(asyncio.run(verify()))
        except SettingsError as error:
            sys.stderr.write(f"{error}\n")
            sys.exit(2)
    run_service("seal", prepare)
