"""Small job steps for the worker tests: read the message, call an agent, commit one result.

Run as a program, this is a real worker process that a test can block and kill.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from datetime import timedelta
from functools import partial
from uuid import UUID

import psycopg
from pydantic import BaseModel

from cybertrace.core.config import DatabaseSettings
from cybertrace.db import audit
from cybertrace.db.logins import Database
from cybertrace.evidence.reader import EvidenceReader
from cybertrace.gateway.client import Checked
from cybertrace.runtime import Pools, Serve, repeat, run_service
from cybertrace.worker.checkpoints import open_checkpointer
from cybertrace.worker.graph import Step
from cybertrace.worker.job import JobRun
from cybertrace.worker.runner import Worker

GATE = 7001  # An advisory lock. A test holds it to stop an agent call.


class Answer(BaseModel):
    value: str = "found"


Call = Callable[[str], Awaitable[Checked[Answer]]]


async def answer(text: str) -> Checked[Answer]:
    return Checked(result=Answer(), model_name="test", repaired=False)


def event_of(run: JobRun) -> UUID:
    return UUID(str(run.job.payload["event_id"]))


async def result_step(reader: EvidenceReader, call: Call, run: JobRun) -> None:
    event_id = event_of(run)
    texts = await reader.read_texts(run.case_id, [event_id], "extraction")
    found = await run.call_agent("extraction", "test-1", partial(call, texts[event_id] or ""))
    async with run.commit() as connection:
        await found.record(connection)
        await audit.log(connection, run.case_id, "test.result", "event", event_id)


async def first_step(run: JobRun) -> None:
    async with run.fenced() as connection:
        await audit.log(connection, run.case_id, "test.first", "event", event_of(run))


def example_steps(engines: Pools, call: Call = answer) -> dict[str, Sequence[Step]]:
    """An extraction job has one step. A conversation job has a step before it."""
    result: Step = partial(result_step, EvidenceReader(engines), call)
    return {"extraction": [result], "conversation": [first_step, result]}


def prepare(databases: DatabaseSettings) -> Serve:
    async def wait_at_gate(text: str) -> Checked[Answer]:
        host, port = databases.address(Database.CASE)
        password = databases.passwords(["case_worker_password"])["case_worker_password"]

        def wait() -> None:
            with psycopg.connect(
                host=host, port=port, user="case_worker", password=password, dbname="case_db"
            ) as connection:
                connection.execute("SET statement_timeout = 0")
                connection.execute("SELECT pg_advisory_xact_lock_shared(%s)", (GATE,))

        await asyncio.to_thread(wait)
        return await answer(text)

    async def serve(engines: Pools) -> None:
        async with open_checkpointer(databases) as checkpointer:
            steps = example_steps(engines, wait_at_gate)
            worker = Worker(engines[Database.CASE], steps, checkpointer, timedelta(seconds=2))

            async def work() -> float:
                return 0 if await worker.run_once() else 0.05

            await repeat(work)

    return serve


if __name__ == "__main__":
    run_service("worker", prepare)
