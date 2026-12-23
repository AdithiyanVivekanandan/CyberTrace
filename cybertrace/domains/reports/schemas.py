"""What the report endpoints answer with."""

from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel

Format = Literal["pdf", "csv", "xlsx", "json", "evidence_zip"]


class JobAccepted(BaseModel):
    """The worker does it. The snapshot or report it makes has the same ID as the job."""

    job_id: UUID


class Snapshot(BaseModel):
    """coverage_complete is computed by the database. Without it only a preview can be made."""

    snapshot_id: UUID
    status: Literal["BUILDING", "READY", "RELEASED", "STALE"]
    coverage_complete: bool | None
    created_at: AwareDatetime


class Export(BaseModel):
    export_id: UUID
    format: Format
    sha256: str
    byte_length: int


class Report(BaseModel):
    report_id: UUID
    snapshot_id: UUID
    version: int
    kind: Literal["partial_preview", "final"]
    released_at: AwareDatetime | None
    exports: list[Export]


class ExportFile(BaseModel):
    export_id: UUID
    report_id: UUID
    format: Format
    sha256: bytes
    content: bytes
