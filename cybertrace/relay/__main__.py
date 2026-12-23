"""Runs the relay and its sweep. Any number may run at once. Run: make relay"""

import asyncio

from cybertrace.core.config import DatabaseSettings
from cybertrace.relay.service import Relay
from cybertrace.runtime import Pools, Serve, repeat, run_service

IDLE_S = 0.5
SWEEP_S = 60


async def serve(engines: Pools) -> None:
    relay = Relay(engines)

    async def deliver() -> float:
        return 0 if await relay.run_once() else IDLE_S

    async def sweep() -> float:
        await relay.sweep()
        await relay.alert_late_events()
        return SWEEP_S

    await asyncio.gather(repeat(deliver), repeat(sweep))


def prepare(_: DatabaseSettings) -> Serve:
    return serve


if __name__ == "__main__":
    run_service("relay", prepare)
