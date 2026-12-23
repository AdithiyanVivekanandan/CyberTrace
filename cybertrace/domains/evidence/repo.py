"""The only reads of evidence_db that the API may make. Each one is written to custody there."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine


@dataclass(frozen=True)
class Stored:
    event_id: UUID
    canonical_text: str | None
    text_sha256: bytes | None
    captured_at: datetime
    integrity_ok: bool
    receipt_id: UUID


@dataclass(frozen=True)
class Recorded:
    """What case_db noted when the event arrived."""

    revision: int
    text_sha256: bytes | None


async def recorded(connection: AsyncConnection, case_id: UUID, event_id: UUID) -> Recorded | None:
    result = await connection.execute(
        text(
            "SELECT coalesce(t.event_revision, 1) AS revision, i.text_sha256 FROM work.inbox i"
            " LEFT JOIN chat.turns t ON t.case_id = i.case_id AND t.event_id = i.event_id"
            " WHERE i.case_id = :case_id AND i.event_id = :event_id"
        ),
        {"case_id": case_id, "event_id": event_id},
    )
    row = result.mappings().first()
    return Recorded(**row) if row else None


async def events(
    evidence: AsyncEngine, case_id: UUID, event_ids: list[UUID], actor: str
) -> Mapping[UUID, Stored]:
    async with evidence.begin() as connection:
        result = await connection.execute(
            text(
                "SELECT e.event_id, e.canonical_text, e.text_sha256, e.captured_at,"
                " e.integrity_ok, capture.receipt_of_event(e.event_id, :case_id) AS receipt_id"
                " FROM unnest(CAST(:ids AS uuid[])) AS wanted(id)"
                " CROSS JOIN LATERAL capture.event_for_case(wanted.id, :case_id, :actor, 'view') e"
            ),
            {"ids": event_ids, "case_id": case_id, "actor": actor},
        )
        return {row["event_id"]: Stored(**row) for row in result.mappings()}


async def receipt(
    evidence: AsyncEngine, case_id: UUID, receipt_id: UUID, actor: str
) -> bytes | None:
    """None unless every event of the receipt belongs to this case. A refusal is recorded too."""
    async with evidence.begin() as connection:
        result = await connection.execute(
            text("SELECT capture.receipt_for_case(:receipt_id, :case_id, :actor, 'download')"),
            {"receipt_id": receipt_id, "case_id": case_id, "actor": actor},
        )
        raw: bytes | None = result.scalar_one()
        return raw
