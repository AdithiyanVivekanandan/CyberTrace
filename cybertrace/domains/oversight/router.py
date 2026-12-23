from uuid import UUID

from fastapi import APIRouter

from cybertrace.api.dependencies import CurrentCaller, PageQuery
from cybertrace.core.paging import Page
from cybertrace.domains.cases import service as cases
from cybertrace.domains.oversight import repo
from cybertrace.domains.oversight.schemas import AuditEntry, Job

router = APIRouter(prefix="/cases/{case_id}", tags=["oversight"])


@router.get("/jobs")
async def list_jobs(caller: CurrentCaller, case_id: UUID, page: PageQuery) -> Page[Job]:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        return await repo.list_jobs(connection, case_id, page)


@router.get("/audit")
async def list_audit(caller: CurrentCaller, case_id: UUID, page: PageQuery) -> Page[AuditEntry]:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        return await repo.list_audit(connection, case_id, page)
