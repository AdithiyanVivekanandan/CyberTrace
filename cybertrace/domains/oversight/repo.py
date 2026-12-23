from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.paging import Page, PageRequest
from cybertrace.db.queries import read_page
from cybertrace.domains.oversight.schemas import AuditEntry, Job

JOBS = text(
    "SELECT job_id, status, job_type, attempts, max_attempts, last_error_code, created_at"
    " FROM work.jobs WHERE case_id = :case_id"
    " ORDER BY created_at DESC, job_id LIMIT :limit OFFSET :offset"
)
AUDIT = text(
    "SELECT entry_id, actor_kind, actor_id, action, target_kind, target_id, at"
    " FROM audit.journal WHERE case_id = :case_id"
    " ORDER BY entry_id DESC LIMIT :limit OFFSET :offset"
)


async def list_jobs(connection: AsyncConnection, case_id: UUID, page: PageRequest) -> Page[Job]:
    return await read_page(connection, JOBS, {"case_id": case_id}, page, Job)


async def list_audit(
    connection: AsyncConnection, case_id: UUID, page: PageRequest
) -> Page[AuditEntry]:
    return await read_page(connection, AUDIT, {"case_id": case_id}, page, AuditEntry)
