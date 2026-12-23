"""The worker loop: claim, run while the heartbeat holds, and give the job back if it fails."""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from datetime import timedelta

from langgraph.checkpoint.base import BaseCheckpointSaver
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from cybertrace.core.logging import LogEvent
from cybertrace.db.transactions import service_transaction
from cybertrace.worker import queue
from cybertrace.worker.failures import JobFailed, failure
from cybertrace.worker.graph import Step, chain, run_graph
from cybertrace.worker.job import AGENT_TIMEOUT_S, JobRun
from cybertrace.worker.queue import Job

logger = logging.getLogger(__name__)
HEARTBEATS_PER_LEASE = 4


class WorkerEvent(LogEvent):
    JOB_DONE = "worker.job_done"
    JOB_FAILED = "worker.job_failed"
    LEASE_LOST = "worker.lease_lost"


class Worker:
    """Runs one job at a time. For more, run more processes."""

    def __init__(
        self,
        engine: AsyncEngine,
        steps: Mapping[str, Sequence[Step]],
        checkpointer: BaseCheckpointSaver[str],
        lease: timedelta,
        agent_timeout_s: float = AGENT_TIMEOUT_S,
    ) -> None:
        self.engine = engine
        self.graphs = {job_type: chain(found, checkpointer) for job_type, found in steps.items()}
        self.lease = lease
        self.agent_timeout_s = agent_timeout_s

    async def run_once(self) -> bool:
        """Claim and run one job. False means that nothing was claimed."""
        async with service_transaction(self.engine) as connection:
            job = await queue.claim(connection, list(self.graphs), self.lease)
        if job:
            await self.run(job)
        return job is not None

    async def run(self, job: Job) -> None:
        run = JobRun(job, self.engine, self.lease, self.agent_timeout_s)
        work = asyncio.create_task(run_graph(self.graphs[job.job_type], run))
        heartbeat = asyncio.create_task(self.keep_alive(run))
        try:
            await asyncio.wait([work, heartbeat], return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            await stop(work, heartbeat)
            await self.give_back(run, JobFailed("WORKER_STOPPED"))
            raise
        if not work.done():
            # The heartbeat failed, so another worker may hold the job. Commit nothing.
            await stop(work, heartbeat)
            logger.warning(WorkerEvent.LEASE_LOST, extra={"job_id": job.job_id})
            return
        await stop(work, heartbeat)
        if error := work.exception():
            await self.give_back(run, failure(error))
        else:
            logger.info(WorkerEvent.JOB_DONE, extra={"job_id": job.job_id})

    async def keep_alive(self, run: JobRun) -> None:
        """Returns only by raising: the lease was lost or the database is gone."""
        while True:
            await asyncio.sleep(self.lease.total_seconds() / HEARTBEATS_PER_LEASE)
            async with run.fenced():
                pass

    async def give_back(self, run: JobRun, failed: JobFailed) -> None:
        extra = {"job_id": run.job.job_id, "attempt": run.job.attempts}
        logger.warning(WorkerEvent.JOB_FAILED, extra=extra)
        outcome = "FAILED" if failed.permanent else "RETRY"
        try:
            async with service_transaction(self.engine, run.case_id) as connection:
                await run.finish(connection, outcome, failed.code)
        except SQLAlchemyError:
            # Lost lease: the other worker decides. No database: the lease runs out.
            logger.exception(WorkerEvent.LEASE_LOST, extra={"job_id": run.job.job_id})


async def stop(*tasks: "asyncio.Task[None]") -> None:
    """Cancel what still runs, and collect every error so that none is reported twice."""
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
