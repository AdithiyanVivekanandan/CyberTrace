"""Evidence: normalized events, references into them, and uploaded documents."""

from typing import Annotated, Self
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator

from cybertrace_contracts.base import (
    Contract,
    LongText,
    Offset,
    PageNumber,
    Ref,
    Sha256,
    Value,
    check_digest,
)
from cybertrace_contracts.names import (
    Direction,
    Environment,
    EventKind,
    Origin,
    Provider,
    SourceKind,
)


class NormalizedEvent(Contract):
    """One stored event. A repeated delivery has the same event_id; an edit has a new revision."""

    event_id: UUID
    receipt_id: UUID
    tenant_id: UUID
    connection_id: UUID
    case_id: UUID | None
    engagement_id: UUID | None
    environment: Environment
    provider: Provider
    kind: EventKind
    provider_event_id: Ref
    provider_thread_ref: Ref | None
    provider_message_ref: Ref | None
    revision: Annotated[int, Field(ge=1)]
    direction: Direction
    origin: Origin
    provider_time: AwareDatetime | None
    captured_at: AwareDatetime
    text: LongText | None
    text_sha256: Sha256 | None
    artifact_ids: Annotated[list[UUID], Field(max_length=50)]

    @model_validator(mode="after")
    def check(self) -> Self:
        if (self.provider == "simulated") != (self.environment == "simulated"):
            raise ValueError("the simulated provider and environment go together")
        if self.kind in ("message_edited", "message_deleted") and not self.provider_message_ref:
            raise ValueError("an edit or deletion must name the message it changes")
        if (self.text is None) != (self.text_sha256 is None):
            raise ValueError("text and text_sha256 go together")
        if self.text is not None and self.text_sha256 is not None:
            check_digest(self.text, self.text_sha256)
        return self


class EvidenceReference(Contract):
    """The exact characters a finding came from: text[start:end] == excerpt."""

    event_id: UUID
    event_revision: Annotated[int, Field(ge=1)]
    text_sha256: Sha256
    source_kind: SourceKind
    page: PageNumber | None
    start: Offset
    end: Offset
    excerpt: Value

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.end - self.start != len(self.excerpt):
            raise ValueError("the excerpt length does not match the span")
        if (self.source_kind == "document") != (self.page is not None):
            raise ValueError("a document source, and only that, has a page")
        return self


class DocumentUpload(Contract):
    """What the backend records about an uploaded file. The file name is only a label."""

    receipt_id: UUID
    event_id: UUID
    artifact_id: UUID
    case_id: UUID
    environment: Environment
    file_name: Annotated[str, Field(min_length=1, max_length=255)]
    media_type: Annotated[str, Field(pattern=r"^application/pdf$")]
    byte_length: Annotated[int, Field(ge=1, le=25_000_000)]
    sha256: Sha256
    uploaded_by: UUID
    uploaded_at: AwareDatetime
