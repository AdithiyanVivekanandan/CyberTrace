"""What has been said with one participant, as the agents may see it."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from cybertrace_contracts.agents import Turn
from cybertrace_contracts.names import SpeakerRole
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.evidence.reader import MAX_EVENTS, EvidenceReader

MAX_ENTRIES = 1_000
# Our own message is part of the conversation only if it was, or may have been, sent.
SENT = ("SUBMITTING", "ACCEPTED", "DELIVERED", "READ", "UNKNOWN")


@dataclass(frozen=True)
class Entry:
    """One stored turn without its text."""

    turn_id: UUID
    supersedes_turn_id: UUID | None
    event_id: UUID
    event_kind: str
    direction: str
    origin: str
    captured_at: datetime
    has_text: bool
    dispatch_status: str | None

    @property
    def speaker(self) -> SpeakerRole:
        if self.direction == "inbound":
            return "participant"
        return "bot" if self.origin == "bot" else "investigator"


async def entries(connection: AsyncConnection, thread_id: UUID) -> list[Entry]:
    """Oldest first. It covers earlier routes of the same conversation in this case too, because
    the send gate counts every message that the platform thread has ever had.
    """
    result = await connection.execute(
        text(
            "SELECT t.turn_id, t.supersedes_turn_id, t.event_id, t.event_kind, t.direction,"
            " t.origin, t.captured_at, i.text_sha256 IS NOT NULL AS has_text,"
            " d.status AS dispatch_status FROM chat.threads this"
            " JOIN chat.threads other ON other.case_id = this.case_id"
            " AND other.connection_id = this.connection_id"
            " AND other.provider_thread_ref = this.provider_thread_ref"
            " JOIN chat.turns t ON t.case_id = other.case_id AND t.thread_id = other.thread_id"
            " JOIN work.inbox i ON i.case_id = t.case_id AND i.event_id = t.event_id"
            " LEFT JOIN chat.dispatches d ON d.case_id = t.case_id"
            " AND d.intent_event_id = t.event_id"
            " WHERE this.thread_id = :thread_id ORDER BY i.capture_seq DESC LIMIT :limit"
        ),
        {"thread_id": thread_id, "limit": MAX_ENTRIES},
    )
    return [Entry(**row) for row in result.mappings()][::-1]


async def workspace(connection: AsyncConnection, case_id: UUID) -> str:
    result = await connection.execute(
        text("SELECT workspace FROM control.cases WHERE case_id = :case_id"), {"case_id": case_id}
    )
    return str(result.scalar_one())


def said(found: list[Entry]) -> list[Entry]:
    """Without replaced versions, deleted messages and replies that never left."""
    replaced = {entry.supersedes_turn_id for entry in found}
    return [
        entry
        for entry in found
        if entry.turn_id not in replaced
        and entry.event_kind != "message_deleted"
        and (entry.direction == "inbound" or entry.dispatch_status in SENT)
    ]


async def with_text(
    reader: EvidenceReader, case_id: UUID, found: list[Entry], purpose: str
) -> list[Turn]:
    """The turns with their exact text. Every read is in the custody record."""
    texts: dict[UUID, str | None] = {}
    ids = [entry.event_id for entry in found if entry.has_text]
    for start in range(0, len(ids), MAX_EVENTS):
        texts |= await reader.read_texts(case_id, ids[start : start + MAX_EVENTS], purpose)
    return [
        Turn(
            event_id=entry.event_id,
            speaker_role=entry.speaker,
            at=entry.captured_at,
            text=(texts.get(entry.event_id) or "")[:20_000],
        )
        for entry in found
    ]
