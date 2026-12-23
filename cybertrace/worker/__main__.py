"""Runs agent jobs. For more at once, start more of these processes. Run: make worker"""

from datetime import timedelta

from cybertrace.agents.team import TEAM
from cybertrace.core.config import DatabaseSettings, WorkerSettings
from cybertrace.db.logins import Database
from cybertrace.evidence.reader import EvidenceReader
from cybertrace.gateway.client import GatewayClient
from cybertrace.runtime import Pools, Serve, repeat, run_service
from cybertrace.worker.checkpoints import open_checkpointer
from cybertrace.worker.runner import Worker
from cybertrace.worker.steps import Tools, build_steps

IDLE_S = 0.5


def prepare(databases: DatabaseSettings) -> Serve:
    settings = WorkerSettings.load()

    async def serve(engines: Pools) -> None:
        async with (
            open_checkpointer(databases) as checkpointer,
            GatewayClient(str(settings.gateway_url)) as model,
        ):
            tools = Tools(EvidenceReader(engines), TEAM, model)
            lease = timedelta(seconds=settings.worker_lease_seconds)
            worker = Worker(engines[Database.CASE], build_steps(tools), checkpointer, lease)

            async def work() -> float:
                return 0 if await worker.run_once() else IDLE_S

            await repeat(work)

    return serve


if __name__ == "__main__":
    run_service("worker", prepare)
