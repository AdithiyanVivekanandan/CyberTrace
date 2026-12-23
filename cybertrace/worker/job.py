"""One attempt at one job. Everything it writes is rolled back once another worker has the job."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from cybertrace.db import audit
from cybertrace.db.transactions import service_transaction
from cybertrace.gateway.client import Checked, InvalidOutputError
from cybertrace.worker import queue
from cybertrace.worker.failures import failure, run_outcome
from cybertrace.worker.queue import Job

AGENT_TIMEOUT_S = 90.0
STATUS_AFTER = {"COMPLETE": "COMPLETE", "RETRY": "RETRY_WAIT", "FAILED": "FAILED"}


@dataclass(frozen=True)
class AgentRun[Result: BaseModel]:
    """A call that gave a valid result. It is recorded as ok together with what follows from it."""

    run_id: UUID
    result: Result
    model_name: str

    async def record(self, connection: AsyncConnection) -> None:
        output = self.result.model_dump_json()
        await queue.finish_run(connection, self.run_id, "ok", self.model_name, output=output)


@dataclass(frozen=True)
class JobRun:
    job: Job
    engine: AsyncEngine
    lease: timedelta
    agent_timeout_s: float = AGENT_TIMEOUT_S

    @property
    def case_id(self) -> UUID:
        return self.job.case_id

    @property
    def event_id(self) -> UUID:
        """The event that this job is about."""
        return UUID(str(self.job.payload["event_id"]))

    @property
    def thread_id(self) -> UUID:
        return UUID(str(self.job.payload["thread_id"]))

    def read(self) -> AbstractAsyncContextManager[AsyncConnection]:
        """A transaction of this case that writes nothing."""
        return service_transaction(self.engine, self.case_id)

    @asynccontextmanager
    async def fenced(self) -> AsyncIterator[AsyncConnection]:
        """A transaction before the last one. It commits only if the job is still ours."""
        async with service_transaction(self.engine, self.case_id) as connection:
            yield connection
            await queue.heartbeat(connection, self.job, self.lease)

    @asynccontextmanager
    async def commit(self) -> AsyncIterator[AsyncConnection]:
        """The last transaction: all results and, as its last statement, complete_job."""
        async with service_transaction(self.engine, self.case_id) as connection:
            yield connection
            await self.finish(connection, "COMPLETE")

    async def finish(
        self, connection: AsyncConnection, outcome: str, error: str | None = None
    ) -> None:
        await audit.emit(
            connection,
            self.case_id,
            "job.updated",
            {"job_id": str(self.job.job_id), "status": STATUS_AFTER[outcome]},
        )
        await queue.complete(connection, self.job, outcome, error)

    async def call_agent[Result: BaseModel](
        self, agent: str, version: str, call: Callable[[], Awaitable[Checked[Result]]]
    ) -> AgentRun[Result]:
        """Call an agent with no transaction open. A failure is recorded and raises JobFailed."""
        async with self.fenced() as connection:
            run_id = await queue.start_run(connection, self.job, agent, version)
        try:
            async with asyncio.timeout(self.agent_timeout_s):
                checked = await call()
        except Exception as error:  # noqa: BLE001 - a teammate's agent may raise anything
            failed = failure(error)
            model_name = error.model_name if isinstance(error, InvalidOutputError) else None
            async with self.fenced() as connection:
                await queue.finish_run(
                    connection, run_id, run_outcome(failed.code), model_name, failed.code
                )
            raise failed from None
        return AgentRun(run_id, checked.result, checked.model_name)
