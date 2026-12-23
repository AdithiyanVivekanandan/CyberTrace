"""The SQL of extractions and observations."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from cybertrace_contracts.agents import DocumentMention, Mention
from cybertrace_contracts.names import Environment, SourceKind
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.domains.intelligence.normalize import NORMALIZER_VERSION, normalize

SOURCE_KINDS: dict[str, SourceKind] = {
    "document_uploaded": "document",
    "page_snapshot": "web_page",
}


@dataclass(frozen=True)
class SourceEvent:
    """An event to extract from."""

    event_id: UUID
    event_kind: str
    revision: int
    thread_id: UUID | None
    author_account_id: UUID | None
    text_sha256: bytes | None
    workspace: str

    @property
    def environment(self) -> Environment:
        return "simulated" if self.workspace == "simulation" else "authorized_test"

    @property
    def kind(self) -> SourceKind:
        return SOURCE_KINDS.get(self.event_kind, "message")


async def source_event(connection: AsyncConnection, event_id: UUID) -> SourceEvent:
    result = await connection.execute(
        text(
            "SELECT i.event_id, i.kind AS event_kind, coalesce(t.event_revision, 1) AS revision,"
            " i.thread_id, t.author_account_id, i.text_sha256, c.workspace FROM work.inbox i"
            " JOIN control.cases c ON c.case_id = i.case_id"
            " LEFT JOIN chat.turns t ON t.case_id = i.case_id AND t.event_id = i.event_id"
            " WHERE i.event_id = :event_id"
        ),
        {"event_id": event_id},
    )
    return SourceEvent(**result.mappings().one())


async def is_extracted(connection: AsyncConnection, source: SourceEvent, processor: str) -> bool:
    result = await connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM intel.extractions WHERE event_id = :event_id"
            " AND event_revision = :revision AND processor_version = :processor)"
        ),
        {"event_id": source.event_id, "revision": source.revision, "processor": processor},
    )
    return bool(result.scalar_one())


async def insert_extraction(
    connection: AsyncConnection,
    case_id: UUID,
    source: SourceEvent,
    processor: str,
    run_id: UUID,
    count: int,
) -> UUID | None:
    """None if this revision was extracted already."""
    result = await connection.execute(
        text(
            "INSERT INTO intel.extractions (extraction_id, case_id, event_id, event_revision,"
            " text_sha256, processor_version, run_id, state, observation_count)"
            " VALUES (:extraction_id, :case_id, :event_id, :revision, :sha256, :processor,"
            " :run_id, 'COMPLETE', :count)"
            " ON CONFLICT (event_id, event_revision, processor_version) DO NOTHING"
            " RETURNING extraction_id"
        ),
        {
            "extraction_id": uuid4(),
            "case_id": case_id,
            "event_id": source.event_id,
            "revision": source.revision,
            "sha256": source.text_sha256,
            "processor": processor,
            "run_id": run_id,
            "count": count,
        },
    )
    found: UUID | None = result.scalar_one_or_none()
    return found


async def insert_observation(
    connection: AsyncConnection,
    case_id: UUID,
    extraction_id: UUID,
    source: SourceEvent,
    mention: Mention,
    deleted_at: datetime | None,
) -> UUID:
    """One finding with the span it was read from."""
    observation_id = uuid4()
    normalized, valid = normalize(mention.obs_type, mention.raw_value)
    values = {
        "observation_id": observation_id,
        "case_id": case_id,
        "extraction_id": extraction_id,
        "obs_type": mention.obs_type,
        "raw_value": mention.raw_value,
        "normalized": normalized,
        "normalizer": NORMALIZER_VERSION,
        "valid": valid,
        "claim_type": mention.claim_type,
        "polarity": mention.polarity,
        "speaker_role": mention.speaker_role,
        # A quoted statement is not the author's own.
        "account_id": source.author_account_id if mention.speaker_role == "participant" else None,
        "deleted_at": deleted_at,
    }
    await connection.execute(
        text(
            "INSERT INTO intel.observations (observation_id, case_id, extraction_id, origin,"
            " obs_type, raw_value, normalized_value, normalizer_version, format_valid,"
            " claim_type, polarity, speaker_role, about_account_id, source_deleted_at)"
            " VALUES (:observation_id, :case_id, :extraction_id, 'extracted', :obs_type,"
            " :raw_value, :normalized, :normalizer, :valid, :claim_type, :polarity,"
            " :speaker_role, :account_id, :deleted_at)"
        ),
        values,
    )
    await connection.execute(
        text(
            "INSERT INTO intel.observation_sources (case_id, observation_id, event_id,"
            " text_sha256, start_cp, end_cp, excerpt, source_kind, page)"
            " VALUES (:case_id, :observation_id, :event_id, :sha256, :start, :end, :excerpt,"
            " :kind, :page)"
        ),
        {
            "case_id": case_id,
            "observation_id": observation_id,
            "event_id": source.event_id,
            "sha256": source.text_sha256,
            "start": mention.start,
            "end": mention.end,
            "excerpt": mention.raw_value,
            "kind": source.kind,
            "page": mention.page if isinstance(mention, DocumentMention) else None,
        },
    )
    return observation_id


async def lock_thread(connection: AsyncConnection, thread_id: UUID) -> None:
    """The relay takes this lock too, so no deletion can slip in while findings are written."""
    await connection.execute(
        text("SELECT 1 FROM chat.threads WHERE thread_id = :thread_id FOR UPDATE"),
        {"thread_id": thread_id},
    )
