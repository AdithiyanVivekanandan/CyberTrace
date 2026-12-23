from typing import Literal
from uuid import UUID

from cybertrace_contracts.names import JobStatus
from pydantic import AwareDatetime, BaseModel


class Job(BaseModel):
    """last_error_code is a code, never message text."""

    job_id: UUID
    status: JobStatus
    job_type: str
    attempts: int
    max_attempts: int
    last_error_code: str | None
    created_at: AwareDatetime


class AuditEntry(BaseModel):
    entry_id: int
    actor_kind: Literal["user", "service", "agent"]
    actor_id: str
    action: str
    target_kind: str
    target_id: str
    at: AwareDatetime
