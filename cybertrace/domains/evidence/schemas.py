from uuid import UUID

from cybertrace_contracts.base import Sha256
from pydantic import AwareDatetime, BaseModel


class Event(BaseModel):
    """text is null if the event has none, or if integrity_ok is false."""

    event_id: UUID
    revision: int
    text: str | None
    text_sha256: Sha256 | None
    captured_at: AwareDatetime
    integrity_ok: bool
    receipt_id: UUID
