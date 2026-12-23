"""Puts work on the job queue, in the caller's transaction."""

import json
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.db import audit


async def enqueue(
    connection: AsyncConnection,
    case_id: UUID,
    job_type: str,
    work_key: str,
    payload: dict[str, str | None],
) -> UUID | None:
    """Add a job and its live update. A second job with the same work key is not created."""
    result = await connection.execute(
        text(
            "INSERT INTO work.jobs (job_id, case_id, work_key, job_type, payload)"
            " VALUES (:job_id, :case_id, :work_key, :job_type, CAST(:payload AS jsonb))"
            " ON CONFLICT (work_key) DO NOTHING RETURNING job_id"
        ),
        {
            "job_id": uuid4(),
            "case_id": case_id,
            "work_key": work_key,
            "job_type": job_type,
            "payload": json.dumps(payload),
        },
    )
    job_id: UUID | None = result.scalar_one_or_none()
    if job_id:
        await audit.emit(
            connection, case_id, "job.updated", {"job_id": str(job_id), "status": "QUEUED"}
        )
    return job_id
