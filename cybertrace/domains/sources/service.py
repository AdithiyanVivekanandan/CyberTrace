"""Approved sources: request, approve, revoke, and the job that has the page fetched.

The worker never fetches. It asks intake, which reads the address from case_db and checks the
approval again.
"""

from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.intake import IntakeClient, IntakeError
from cybertrace.core.paging import Page, PageRequest
from cybertrace.db import audit, jobs
from cybertrace.db.idempotency import Reply, RequestKey, run_once
from cybertrace.domains.auth.service import Caller
from cybertrace.domains.cases import service as cases
from cybertrace.domains.sources import repo
from cybertrace.domains.sources.schemas import NewSource, Source
from cybertrace.worker.failures import JobFailed
from cybertrace.worker.job import JobRun


async def find(connection: AsyncConnection, case_id: UUID, source_id: UUID) -> Source | None:
    return await repo.find(connection, case_id, source_id)


async def list_sources(caller: Caller, case_id: UUID, page: PageRequest) -> Page[Source]:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        return await repo.list_sources(connection, case_id, page)


async def request_source(caller: Caller, case_id: UUID, key: RequestKey, new: NewSource) -> Reply:
    async with caller.case_transaction(case_id) as connection:
        await cases.writable_case(connection, case_id)

        async def work() -> Reply:
            source_id = uuid4()
            await repo.insert(connection, case_id, source_id, caller.me.user_id, new)
            await audit.log(connection, case_id, "source.request", "source", source_id)
            return Reply.of(201, cases.found(await repo.find(connection, case_id, source_id)))

        return await run_once(connection, caller.me.user_id, "source.request", key, work)


async def approve(caller: Caller, case_id: UUID, source_id: UUID, key: RequestKey) -> Reply:
    """Only the lead. The job that fetches the page is made in the same transaction."""
    async with caller.case_transaction(case_id) as connection:
        await cases.writable_case(connection, case_id)

        async def work() -> Reply:
            cases.found(await repo.find(connection, case_id, source_id))
            await repo.approve(connection, source_id)
            payload: dict[str, str | None] = {"source_id": str(source_id)}
            work_key = f"source_fetch:{source_id}"
            await jobs.enqueue(connection, case_id, "source_fetch", work_key, payload)
            return Reply.of(200, cases.found(await repo.find(connection, case_id, source_id)))

        return await run_once(connection, caller.me.user_id, "source.approve", key, work)


async def revoke(caller: Caller, case_id: UUID, source_id: UUID, key: RequestKey) -> Reply:
    async with caller.case_transaction(case_id) as connection:
        await cases.writable_case(connection, case_id)

        async def work() -> Reply:
            cases.found(await repo.find(connection, case_id, source_id))
            await repo.revoke(connection, source_id)
            return Reply.of(200, cases.found(await repo.find(connection, case_id, source_id)))

        return await run_once(connection, caller.me.user_id, "source.revoke", key, work)


async def fetch(intake: IntakeClient, run: JobRun) -> None:
    """The source_fetch job. A source that was revoked while the job waited is left alone."""
    source_id = UUID(str(run.job.payload["source_id"]))
    async with run.read() as connection:
        source = await find(connection, run.case_id, source_id)
    usable = source is not None and source.approved_at is not None and source.revoked_at is None
    if usable:
        try:
            await intake.fetch_source(source_id)
        except IntakeError as error:
            raise JobFailed(error.reason, permanent=not error.retry) from None
    async with run.commit() as connection:
        action = "source.fetch" if usable else "source.skip"
        await audit.log(connection, run.case_id, action, "source", source_id)
