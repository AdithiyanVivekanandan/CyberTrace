"""Runs agent jobs. For more at once, start more of these processes. Run: make worker"""

from datetime import timedelta

from cybertrace.agents.team import build_team
from cybertrace.core.config import DatabaseSettings, WorkerSettings
from cybertrace.core.http import create_http_client
from cybertrace.core.intake import IntakeClient
from cybertrace.db.logins import Database
from cybertrace.evidence.reader import EvidenceReader
from cybertrace.gateway.client import GatewayClient
from cybertrace.runtime import Pools, Serve, repeat, run_service
from cybertrace.worker.checkpoints import open_checkpointer
from cybertrace.worker.runner import Worker
from cybertrace.worker.steps import build_steps
from cybertrace.worker.tools import Tools

IDLE_S = 0.5


def prepare(databases: DatabaseSettings) -> Serve:
    settings = WorkerSettings.load()
    # A plugged-in module that cannot be imported stops the worker here, before it takes a job.
    team = build_team(settings.agents)

    async def serve(engines: Pools) -> None:
        async with (
            open_checkpointer(databases) as checkpointer,
            GatewayClient(str(settings.gateway_url)) as model,
            create_http_client() as http,
        ):
            intake = IntakeClient.configured(http, settings)
            tools = Tools(EvidenceReader(engines), team, model, intake)
            lease = timedelta(seconds=settings.worker_lease_seconds)
            worker = Worker(engines[Database.CASE], build_steps(tools), checkpointer, lease)

            async def work() -> float:
                return 0 if await worker.run_once() else IDLE_S

            await repeat(work)

    return serve


if __name__ == "__main__":
    run_service("worker", prepare)
