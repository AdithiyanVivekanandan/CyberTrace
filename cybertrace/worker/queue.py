"""The SQL of the job queue and of the record of agent calls."""

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


@dataclass(frozen=True)
class Job:
    job_id: UUID
    case_id: UUID
    job_type: str
    payload: dict[str, str | None]
    lease_token: UUID
    attempts: int


async def claim(connection: AsyncConnection, job_types: list[str], lease: timedelta) -> Job | None:
    result = await connection.execute(
        text(
            "SELECT job_id, case_id, job_type, payload, lease_token, attempts"
            " FROM work.claim_job(CAST(:types AS text[]), :lease)"
        ),
        {"types": job_types, "lease": lease},
    )
    row = result.mappings().first()
    return Job(**row) if row else None


async def heartbeat(connection: AsyncConnection, job: Job, lease: timedelta) -> None:
    """Raises CT409 if this worker no longer holds the job."""
    await connection.execute(
        text("SELECT work.heartbeat(:job_id, :token, :lease)"),
        {"job_id": job.job_id, "token": job.lease_token, "lease": lease},
    )


async def complete(
    connection: AsyncConnection, job: Job, outcome: str, error: str | None = None
) -> None:
    """outcome is COMPLETE, RETRY or FAILED. Raises CT409 if the lease was lost."""
    await connection.execute(
        text("SELECT work.complete_job(:job_id, :token, :outcome, :error)"),
        {"job_id": job.job_id, "token": job.lease_token, "outcome": outcome, "error": error},
    )


async def start_run(connection: AsyncConnection, job: Job, agent: str, prompt_version: str) -> UUID:
    """Record a call before it is made, so that a killed worker leaves a trace of it."""
    run_id = uuid4()
    await connection.execute(
        text(
            "INSERT INTO work.agent_runs (run_id, case_id, job_id, attempt, invocation_no,"
            " agent, model_name, model_location, prompt_version, schema_version)"
            " SELECT :run_id, :case_id, :job_id, :attempt, coalesce(max(invocation_no), 0) + 1,"
            " :agent, 'unknown', 'local', :prompt_version, '1' FROM work.agent_runs"
            " WHERE job_id = :job_id AND attempt = :attempt"
        ),
        {
            "run_id": run_id,
            "case_id": job.case_id,
            "job_id": job.job_id,
            "attempt": job.attempts,
            "agent": agent,
            "prompt_version": prompt_version,
        },
    )
    return run_id


async def finish_run(
    connection: AsyncConnection,
    run_id: UUID,
    outcome: str,
    model_name: str | None = None,
    error: str | None = None,
    output: str | None = None,
) -> None:
    await connection.execute(
        text(
            "UPDATE work.agent_runs SET finished_at = now(), outcome = :outcome,"
            " model_name = coalesce(:model_name, model_name), error_code = :error,"
            " validated_output = CAST(:output AS jsonb) WHERE run_id = :run_id"
        ),
        {
            "run_id": run_id,
            "outcome": outcome,
            "model_name": model_name,
            "error": error,
            "output": output,
        },
    )
