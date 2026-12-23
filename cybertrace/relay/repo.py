"""The SQL of the relay. The first part uses evidence_db, the second one case_db."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

LEASE_S = 60
MAX_RETRY_S = 300


@dataclass(frozen=True)
class CapturedEvent:
    """An event without its text. The relay's login cannot read text."""

    event_id: UUID
    capture_seq: int
    tenant_id: UUID
    case_id: UUID | None
    engagement_id: UUID | None
    route_id: UUID | None
    kind: str
    direction: str
    origin: str
    connection_id: UUID
    provider_thread_ref: str | None
    provider_message_ref: str | None
    revision: int
    text_sha256: bytes | None
    captured_at: datetime
    provider_event_id: str
    provider_time: datetime | None


@dataclass(frozen=True)
class MessageHistory:
    """All stored events of one message: the original, its edits and its deletion."""

    event_ids: list[UUID]
    first_seq: int


@dataclass(frozen=True)
class Routing:
    conversation: str
    extraction: str
    extraction_job: str


@dataclass(frozen=True)
class Thread:
    thread_id: UUID
    may_reply: bool


@dataclass(frozen=True)
class EarlierTurn:
    turn_id: UUID
    revision: int


async def lease_events(evidence: AsyncConnection, token: UUID, limit: int) -> list[CapturedEvent]:
    """Take the oldest events that are due. Another relay skips them until the lease ends."""
    result = await evidence.execute(
        text(
            "WITH due AS (SELECT o.event_id FROM transport.outbox o"
            " JOIN capture.events e ON e.event_id = o.event_id"
            " WHERE o.state = 'pending' AND o.next_run_at <= now()"
            " AND (o.lease_until IS NULL OR o.lease_until < now())"
            " ORDER BY e.capture_seq FOR UPDATE OF o SKIP LOCKED LIMIT :limit),"
            " leased AS (UPDATE transport.outbox o SET lease_token = :token,"
            " lease_until = now() + make_interval(secs => :lease), attempts = o.attempts + 1"
            " FROM due WHERE o.event_id = due.event_id RETURNING o.event_id)"
            " SELECT e.event_id, e.capture_seq, e.tenant_id, e.case_id, e.engagement_id,"
            " e.route_id, e.kind, e.direction, e.origin, e.connection_id, e.provider_thread_ref,"
            " e.provider_message_ref, e.revision, e.text_sha256, e.captured_at,"
            " e.provider_event_id, e.provider_time"
            " FROM leased JOIN capture.events e ON e.event_id = leased.event_id"
            " ORDER BY e.capture_seq"
        ),
        {"token": token, "limit": limit, "lease": LEASE_S},
    )
    return [CapturedEvent(**row) for row in result.mappings()]


async def message_history(evidence: AsyncConnection, event: CapturedEvent) -> MessageHistory:
    result = await evidence.execute(
        text(
            "SELECT event_id, capture_seq FROM capture.events"
            " WHERE connection_id = :connection_id AND provider_thread_ref = :thread_ref"
            " AND provider_message_ref = :message_ref AND direction = 'inbound'"
        ),
        {
            "connection_id": event.connection_id,
            "thread_ref": event.provider_thread_ref,
            "message_ref": event.provider_message_ref,
        },
    )
    rows = result.all()
    first = min([row.capture_seq for row in rows], default=event.capture_seq)
    return MessageHistory([row.event_id for row in rows], first)


async def mark_delivered(evidence: AsyncConnection, event_id: UUID, token: UUID) -> None:
    await evidence.execute(
        text(
            "UPDATE transport.outbox SET state = 'delivered', delivered_at = now(),"
            " lease_token = NULL, lease_until = NULL, last_error = NULL"
            " WHERE event_id = :event_id AND lease_token = :token"
        ),
        {"event_id": event_id, "token": token},
    )


async def mark_retry(evidence: AsyncConnection, event_id: UUID, token: UUID, error: str) -> None:
    """Try again later: after 2 seconds, then 4, up to 5 minutes. An event is never given up."""
    await evidence.execute(
        text(
            "UPDATE transport.outbox SET lease_token = NULL, lease_until = NULL,"
            " last_error = :error, next_run_at = now()"
            " + make_interval(secs => least(power(2, least(attempts, 20)), :longest))"
            " WHERE event_id = :event_id AND lease_token = :token"
        ),
        {"event_id": event_id, "token": token, "error": error, "longest": MAX_RETRY_S},
    )


async def events_marked_done(
    evidence: AsyncConnection, after_seq: int, limit: int
) -> list[tuple[int, UUID, UUID]]:
    """Events of a case that nobody is going to relay: sequence, tenant and event."""
    result = await evidence.execute(
        text(
            "SELECT e.capture_seq, e.tenant_id, e.event_id FROM capture.events e"
            " LEFT JOIN transport.outbox o ON o.event_id = e.event_id"
            " WHERE e.case_id IS NOT NULL AND e.capture_seq > :after_seq"
            " AND o.state IS DISTINCT FROM 'pending'"
            " AND e.captured_at < now() - interval '1 minute'"
            " ORDER BY e.capture_seq LIMIT :limit"
        ),
        {"after_seq": after_seq, "limit": limit},
    )
    return [(row.capture_seq, row.tenant_id, row.event_id) for row in result]


async def queue_again(evidence: AsyncConnection, event_ids: list[UUID]) -> None:
    await evidence.execute(
        text(
            "INSERT INTO transport.outbox AS o (event_id, work_kind)"
            " SELECT unnest(CAST(:event_ids AS uuid[])), 'relay_to_case_db'"
            " ON CONFLICT (event_id) DO UPDATE SET state = 'pending', next_run_at = now(),"
            " lease_token = NULL, lease_until = NULL, delivered_at = NULL"
            " WHERE o.state <> 'pending'"
        ),
        {"event_ids": event_ids},
    )


async def cases_with_late_events(evidence: AsyncConnection) -> list[tuple[UUID | None, int]]:
    """Cases with events that have waited for more than five minutes, and how many."""
    result = await evidence.execute(
        text(
            "SELECT e.case_id, count(*) AS late FROM transport.outbox o"
            " JOIN capture.events e ON e.event_id = o.event_id"
            " WHERE o.state = 'pending' AND e.captured_at < now() - interval '5 minutes'"
            " GROUP BY e.case_id LIMIT 1000"
        )
    )
    return [(row.case_id, row.late) for row in result]


async def missing_events(
    case: AsyncConnection, tenant_ids: list[UUID], event_ids: list[UUID]
) -> list[UUID]:
    result = await case.execute(
        text("SELECT work.missing_events(CAST(:tenant_ids AS uuid[]), CAST(:event_ids AS uuid[]))"),
        {"tenant_ids": tenant_ids, "event_ids": event_ids},
    )
    return list(result.scalars())


async def find_routing(case: AsyncConnection, kind: str, origin: str) -> Routing | None:
    result = await case.execute(
        text(
            "SELECT conversation, extraction, extraction_job FROM work.event_routing"
            " WHERE kind = :kind AND origin = :origin"
        ),
        {"kind": kind, "origin": origin},
    )
    row = result.mappings().first()
    return Routing(**row) if row else None


async def lock_thread(case: AsyncConnection, event: CapturedEvent) -> Thread:
    """Create the thread of the event's route if needed, and let no other relay change it."""
    await case.execute(
        text(
            "INSERT INTO chat.threads (thread_id, case_id, engagement_id, route_id,"
            " connection_id, provider_thread_ref) VALUES (:thread_id, :case_id, :engagement_id,"
            " :route_id, :connection_id, :thread_ref) ON CONFLICT (route_id) DO NOTHING"
        ),
        {
            "thread_id": uuid4(),
            "case_id": event.case_id,
            "engagement_id": event.engagement_id,
            "route_id": event.route_id,
            "connection_id": event.connection_id,
            "thread_ref": event.provider_thread_ref,
        },
    )
    result = await case.execute(
        text(
            "SELECT t.thread_id, e.mode = 'ACTIVE' AND e.reply_allowed AND e.expires_at > now()"
            " AND NOT t.automation_hold AS may_reply FROM chat.threads t"
            " JOIN control.engagements e ON e.engagement_id = t.engagement_id"
            " WHERE t.route_id = :route_id FOR UPDATE OF t"
        ),
        {"route_id": event.route_id},
    )
    return Thread(**result.mappings().one())


async def insert_inbox(case: AsyncConnection, event: CapturedEvent, thread_id: UUID | None) -> bool:
    """False if the event arrived before. Then nothing else may be written for it."""
    result = await case.execute(
        text(
            "INSERT INTO work.inbox (tenant_id, event_id, case_id, thread_id, kind, origin,"
            " capture_seq, text_sha256) VALUES (:tenant_id, :event_id, :case_id, :thread_id,"
            " :kind, :origin, :capture_seq, :text_sha256)"
            " ON CONFLICT (tenant_id, event_id) DO NOTHING"
        ),
        {
            "tenant_id": event.tenant_id,
            "event_id": event.event_id,
            "case_id": event.case_id,
            "thread_id": thread_id,
            "kind": event.kind,
            "origin": event.origin,
            "capture_seq": event.capture_seq,
            "text_sha256": event.text_sha256,
        },
    )
    return result.rowcount == 1


async def find_author(case: AsyncConnection, event: CapturedEvent) -> UUID:
    """The participant's account. In a private chat the thread is the person."""
    key = {
        "case_id": event.case_id,
        "connection_id": event.connection_id,
        "account_ref": event.provider_thread_ref,
    }
    await case.execute(
        text(
            "INSERT INTO chat.accounts (account_id, case_id, provider, connection_id,"
            " provider_account_ref, kind) SELECT :account_id, :case_id, provider, connection_id,"
            " :account_ref, 'participant' FROM channel.connections"
            " WHERE connection_id = :connection_id"
            " ON CONFLICT (case_id, connection_id, provider_account_ref) DO NOTHING"
        ),
        {"account_id": uuid4(), **key},
    )
    result = await case.execute(
        text(
            "SELECT account_id FROM chat.accounts WHERE case_id = :case_id"
            " AND connection_id = :connection_id AND provider_account_ref = :account_ref"
        ),
        key,
    )
    account_id: UUID = result.scalar_one()
    return account_id


async def turns_of(case: AsyncConnection, history: MessageHistory) -> list[EarlierTurn]:
    result = await case.execute(
        text(
            "SELECT turn_id, event_revision AS revision FROM chat.turns"
            " WHERE event_id = ANY (CAST(:event_ids AS uuid[])) ORDER BY event_revision"
        ),
        {"event_ids": history.event_ids},
    )
    return [EarlierTurn(**row) for row in result.mappings()]


async def is_latest(case: AsyncConnection, thread_id: UUID, history: MessageHistory) -> bool:
    """Whether nobody has said anything after this message."""
    result = await case.execute(
        text(
            "SELECT NOT EXISTS (SELECT 1 FROM chat.turns t"
            " JOIN work.inbox i ON i.case_id = t.case_id AND i.event_id = t.event_id"
            " WHERE t.thread_id = :thread_id AND t.event_revision = 1"
            " AND i.capture_seq > :first_seq"
            " AND t.event_id <> ALL (CAST(:event_ids AS uuid[])))"
        ),
        {
            "thread_id": thread_id,
            "first_seq": history.first_seq,
            "event_ids": history.event_ids,
        },
    )
    return bool(result.scalar_one())


async def insert_turn(
    case: AsyncConnection,
    event: CapturedEvent,
    thread_id: UUID,
    author_id: UUID | None,
    supersedes: UUID | None,
) -> None:
    await case.execute(
        text(
            "INSERT INTO chat.turns (turn_id, case_id, thread_id, seq, event_id, event_kind,"
            " event_revision, text_sha256, direction, origin, author_account_id,"
            " supersedes_turn_id, captured_at)"
            " SELECT :turn_id, :case_id, :thread_id, coalesce(max(seq), 0) + 1, :event_id, :kind,"
            " :revision, :text_sha256, :direction, :origin, :author_id, :supersedes, :captured_at"
            " FROM chat.turns WHERE thread_id = :thread_id"
        ),
        {
            "turn_id": uuid4(),
            "case_id": event.case_id,
            "thread_id": thread_id,
            "event_id": event.event_id,
            "kind": event.kind,
            "revision": event.revision,
            "text_sha256": event.text_sha256,
            "direction": event.direction,
            "origin": event.origin,
            "author_id": author_id,
            "supersedes": supersedes,
            "captured_at": event.captured_at,
        },
    )
    await case.execute(
        text(
            "UPDATE chat.threads SET timeline_version = timeline_version + 1"
            " WHERE thread_id = :thread_id"
        ),
        {"thread_id": thread_id},
    )


async def note_inbound(case: AsyncConnection, event: CapturedEvent) -> None:
    await case.execute(
        text(
            "UPDATE channel.connections"
            " SET last_inbound_at = greatest(last_inbound_at, :captured_at)"
            " WHERE connection_id = :connection_id"
        ),
        {"connection_id": event.connection_id, "captured_at": event.captured_at},
    )


async def invalidate_drafts(case: AsyncConnection, thread_id: UUID) -> list[UUID]:
    result = await case.execute(
        text(
            "UPDATE chat.proposals SET status = 'STALE' WHERE thread_id = :thread_id"
            " AND status IN ('DRAFT', 'NEEDS_REVIEW', 'ALLOWED') RETURNING proposal_id"
        ),
        {"thread_id": thread_id},
    )
    return list(result.scalars())


async def flag_findings(
    case: AsyncConnection, history: MessageHistory, deleted_at: datetime
) -> int:
    result = await case.execute(
        text(
            "UPDATE intel.observations o SET source_deleted_at = :deleted_at"
            " FROM intel.observation_sources s WHERE s.observation_id = o.observation_id"
            " AND s.event_id = ANY (CAST(:event_ids AS uuid[])) AND o.source_deleted_at IS NULL"
        ),
        {"event_ids": history.event_ids, "deleted_at": deleted_at},
    )
    return result.rowcount


async def lock_engagement(connection: AsyncConnection, engagement_id: UUID) -> None:
    """The lock under which the dispatcher records the outcome of a send."""
    await connection.execute(
        text("SELECT control.engagement_lock(:engagement_id)"), {"engagement_id": engagement_id}
    )


async def find_dispatch(
    connection: AsyncConnection, thread_id: UUID, message_ref: str | None
) -> UUID | None:
    result = await connection.execute(
        text(
            "SELECT dispatch_id FROM chat.dispatches"
            " WHERE thread_id = :thread_id AND provider_message_ref = :message_ref"
        ),
        {"thread_id": thread_id, "message_ref": message_ref},
    )
    return result.scalar_one_or_none()


async def is_sending(connection: AsyncConnection, thread_id: UUID) -> bool:
    result = await connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM chat.dispatches"
            " WHERE thread_id = :thread_id AND status = 'SUBMITTING')"
        ),
        {"thread_id": thread_id},
    )
    return bool(result.scalar_one())


async def insert_delivery_event(
    connection: AsyncConnection,
    case_id: UUID,
    dispatch_id: UUID,
    status: str,
    event: CapturedEvent,
) -> None:
    await connection.execute(
        text(
            "INSERT INTO chat.delivery_events"
            " (case_id, dispatch_id, status, event_id, provider_time)"
            " VALUES (:case_id, :dispatch_id, :status, :event_id, :provider_time)"
            " ON CONFLICT DO NOTHING"
        ),
        {
            "case_id": case_id,
            "dispatch_id": dispatch_id,
            "status": status,
            "event_id": event.event_id,
            "provider_time": event.provider_time,
        },
    )


async def advance_dispatch(connection: AsyncConnection, dispatch_id: UUID, status: str) -> bool:
    """Move a sent dispatch forward. False if the statuses came out of order."""
    result = await connection.execute(
        text(
            "UPDATE chat.dispatches d SET status = :status WHERE dispatch_id = :id"
            " AND d.status IN ('ACCEPTED', 'DELIVERED') AND EXISTS ("
            "SELECT 1 FROM chat.dispatch_transitions t"
            " WHERE t.from_status = d.status AND t.to_status = :status)"
            " RETURNING dispatch_id"
        ),
        {"id": dispatch_id, "status": status},
    )
    return result.first() is not None
