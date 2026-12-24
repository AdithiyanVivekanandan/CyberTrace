import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from cybertrace.db import audit
from cybertrace.db.logins import Database
from cybertrace.db.transactions import service_transaction

MAX_EVENTS = 200


@dataclass(frozen=True)
class StoredText:
    case_id: UUID | None
    canonical_text: str | None
    text_sha256: bytes | None


class EvidenceError(Exception):
    """Processing must stop. The custody record says why."""


class EvidenceMismatchError(EvidenceError):
    """The stored text is not the text that the relay announced."""


class EvidenceNotFoundError(EvidenceError):
    """The case has no such event."""


class EvidenceReader:
    def __init__(self, engines: Mapping[Database, AsyncEngine]) -> None:
        self.evidence = engines[Database.EVIDENCE]
        self.case = engines[Database.CASE]

    async def read_texts(
        self, case_id: UUID, event_ids: list[UUID], purpose: str
    ) -> dict[UUID, str | None]:
        """The exact text of these events of one case. None means that the event has no text.

        The digest in case_db was stored when the event arrived, so a later change of either
        database is noticed. Nothing is returned unless every event passes.
        """
        if len(event_ids) > MAX_EVENTS:
            raise ValueError(f"at most {MAX_EVENTS} events at once")
        async with service_transaction(self.case, case_id) as case:
            expected = await expected_digests(case, case_id, event_ids)
        results = {}
        async with self.evidence.begin() as evidence:
            stored = await stored_texts(evidence, event_ids)
            for event_id in event_ids:
                results[event_id] = compare(case_id, stored.get(event_id), expected, event_id)
                await write_custody(evidence, case_id, event_id, purpose, results[event_id])
        if "mismatch" in results.values():
            await self.raise_alarm(case_id, [key for key in results if results[key] == "mismatch"])
            raise EvidenceMismatchError
        if "denied" in results.values():
            raise EvidenceNotFoundError
        return {event_id: stored[event_id].canonical_text for event_id in event_ids}

    async def text_of_upload(self, event_id: UUID) -> UUID | None:
        """The event that holds the text of an uploaded file. None if it could not be read."""
        async with self.evidence.begin() as evidence:
            result = await evidence.execute(
                text(
                    "SELECT t.event_id FROM capture.events o JOIN capture.events t"
                    " ON t.provider = o.provider AND t.connection_id = o.connection_id"
                    " AND t.kind = o.kind AND t.provider_event_id = o.provider_event_id"
                    " AND t.revision > o.revision WHERE o.event_id = :event_id"
                ),
                {"event_id": event_id},
            )
            found: UUID | None = result.scalar_one_or_none()
            return found

    async def message_ref(self, event_id: UUID) -> str | None:
        """For a fetched page, the source that it came from."""
        async with self.evidence.begin() as evidence:
            result = await evidence.execute(
                text("SELECT provider_message_ref FROM capture.events WHERE event_id = :event_id"),
                {"event_id": event_id},
            )
            found: str | None = result.scalar_one_or_none()
            return found

    async def events_of(self, case_id: UUID) -> list[tuple[UUID, str | None]]:
        """Every captured event of a case and the digest of its text, without any content."""
        async with self.evidence.begin() as evidence:
            result = await evidence.execute(
                text(
                    "SELECT event_id, encode(text_sha256, 'hex') FROM capture.events"
                    " WHERE case_id = :case_id ORDER BY capture_seq"
                ),
                {"case_id": case_id},
            )
            return [(row[0], row[1]) for row in result]

    async def originals(
        self, case_id: UUID, event_ids: list[UUID], user_id: UUID
    ) -> list[tuple[str, bytes]]:
        """The received bytes behind these events, as (file name, bytes). A receipt that also holds
        events of another case is refused by the database and left out.
        """
        async with self.evidence.begin() as evidence:
            result = await evidence.execute(
                text(
                    "SELECT r, capture.receipt_for_case(r, :case_id, :actor, 'export') AS raw"
                    " FROM (SELECT DISTINCT first_receipt_id AS r FROM capture.events"
                    " WHERE event_id = ANY (CAST(:event_ids AS uuid[]))) q ORDER BY r"
                ),
                {"case_id": case_id, "event_ids": event_ids, "actor": str(user_id)},
            )
            return [(f"originals/{row.r}.bin", bytes(row.raw)) for row in result if row.raw]

    async def deleted_at(self, event_id: UUID) -> datetime | None:
        """When the platform deleted the message of this event, if it did."""
        async with self.evidence.begin() as evidence:
            result = await evidence.execute(
                text(
                    "SELECT max(d.captured_at) FROM capture.events o JOIN capture.events d"
                    " ON d.connection_id = o.connection_id"
                    " AND d.provider_thread_ref = o.provider_thread_ref"
                    " AND d.provider_message_ref = o.provider_message_ref"
                    " WHERE o.event_id = :event_id AND d.kind = 'message_deleted'"
                ),
                {"event_id": event_id},
            )
            found: datetime | None = result.scalar_one()
            return found

    async def raise_alarm(self, case_id: UUID, event_ids: list[UUID]) -> None:
        async with service_transaction(self.case, case_id) as case:
            await record_mismatch(case, case_id, event_ids)


async def record_mismatch(case: AsyncConnection, case_id: UUID, event_ids: list[UUID]) -> None:
    """Stored evidence is not what it was. Record it and tell the dashboard."""
    for event_id in event_ids:
        await audit.log(case, case_id, "evidence.mismatch", "event", event_id)
    await audit.emit(case, case_id, "alert", {"code": "evidence_mismatch"})


def compare(
    case_id: UUID,
    stored: StoredText | None,
    expected: Mapping[UUID, bytes | None],
    event_id: UUID,
) -> str:
    """The result for the custody record: ok, denied or mismatch."""
    if stored is None or stored.case_id != case_id or event_id not in expected:
        return "denied"
    content = stored.canonical_text
    actual = None if content is None else hashlib.sha256(content.encode()).digest()
    return "ok" if actual == stored.text_sha256 == expected[event_id] else "mismatch"


async def expected_digests(
    case: AsyncConnection, case_id: UUID, event_ids: list[UUID]
) -> dict[UUID, bytes | None]:
    result = await case.execute(
        text(
            "SELECT event_id, text_sha256 FROM work.inbox"
            " WHERE case_id = :case_id AND event_id = ANY (CAST(:event_ids AS uuid[]))"
        ),
        {"case_id": case_id, "event_ids": event_ids},
    )
    return {row.event_id: row.text_sha256 for row in result}


async def stored_texts(evidence: AsyncConnection, event_ids: list[UUID]) -> dict[UUID, StoredText]:
    result = await evidence.execute(
        text(
            "SELECT event_id, case_id, canonical_text, text_sha256 FROM capture.events"
            " WHERE event_id = ANY (CAST(:event_ids AS uuid[]))"
        ),
        {"event_ids": event_ids},
    )
    return {
        row.event_id: StoredText(row.case_id, row.canonical_text, row.text_sha256) for row in result
    }


async def write_custody(
    evidence: AsyncConnection, case_id: UUID, event_id: UUID, purpose: str, outcome: str
) -> None:
    await evidence.execute(
        text(
            "INSERT INTO capture.custody"
            " (actor_kind, actor_id, action, target_kind, target_id, case_id, purpose, result)"
            " VALUES ('service', session_user, 'read', 'event', :event_id, :case_id, :purpose,"
            " :outcome)"
        ),
        {"event_id": event_id, "case_id": case_id, "purpose": purpose, "outcome": outcome},
    )
