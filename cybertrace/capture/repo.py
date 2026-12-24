"""The SQL of capture. The first part asks case_db for routes, the second writes evidence_db."""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

COLLECTOR_VERSION = "capture-1"


@dataclass(frozen=True)
class ConnectionInfo:
    connection_id: UUID
    tenant_id: UUID
    provider: str
    environment: str
    receive_mode: str
    auth_state: str
    secret_ref: str | None
    account_ref: str


@dataclass(frozen=True)
class RouteInfo:
    """The case an event belongs to. A document or page has a case but no route."""

    route_id: UUID | None
    case_id: UUID
    engagement_id: UUID | None


class NewEvent(Protocol):
    """What an event to be stored says. A connector's ParsedEvent is one."""

    @property
    def kind(self) -> str: ...
    @property
    def provider_event_id(self) -> str: ...
    @property
    def thread_ref(self) -> str | None: ...
    @property
    def message_ref(self) -> str | None: ...
    @property
    def text(self) -> str | None: ...
    @property
    def provider_time(self) -> datetime | None: ...


@dataclass(frozen=True)
class AddedEvent:
    """An event that the system writes itself: about a file, a page or a visit."""

    kind: str
    provider_event_id: str
    message_ref: str | None
    text: str | None
    thread_ref: str | None = None
    provider_time: None = None


@dataclass(frozen=True)
class IntakeConnection:
    connection_id: UUID
    tenant_id: UUID
    provider: str
    environment: str


async def find_connection(case: AsyncConnection, connection_id: UUID) -> ConnectionInfo | None:
    result = await case.execute(
        text(
            "SELECT tenant_id, provider, environment, receive_mode, auth_state, secret_ref,"
            " account_ref FROM control.resolve_connection(:connection_id)"
        ),
        {"connection_id": connection_id},
    )
    row = result.mappings().first()
    return ConnectionInfo(connection_id=connection_id, **row) if row else None


async def find_route(
    case: AsyncConnection, connection_id: UUID, thread_ref: str
) -> RouteInfo | None:
    result = await case.execute(
        text(
            "SELECT route_id, case_id, engagement_id"
            " FROM control.resolve_route(:connection_id, :thread_ref)"
        ),
        {"connection_id": connection_id, "thread_ref": thread_ref},
    )
    row = result.mappings().first()
    return RouteInfo(**row) if row else None


async def had_route(case: AsyncConnection, connection_id: UUID, thread_ref: str) -> bool:
    result = await case.execute(
        text("SELECT control.thread_had_route(:connection_id, :thread_ref)"),
        {"connection_id": connection_id, "thread_ref": thread_ref},
    )
    return bool(result.scalar_one())


async def poll_cursor(case: AsyncConnection, connection_id: UUID) -> str | None:
    result = await case.execute(
        text("SELECT channel.poll_cursor(:connection_id)"), {"connection_id": connection_id}
    )
    cursor: str | None = result.scalar_one()
    return cursor


async def move_poll_cursor(case: AsyncConnection, connection_id: UUID, cursor: str) -> None:
    await case.execute(
        text("SELECT channel.move_poll_cursor(:connection_id, :cursor)"),
        {"connection_id": connection_id, "cursor": cursor},
    )


async def intake_connection(
    case: AsyncConnection, case_id: UUID, provider: str
) -> IntakeConnection | None:
    """The tenant's connection for uploads or pages. None if the case is not open."""
    result = await case.execute(
        text(
            "SELECT connection_id, tenant_id, provider, environment"
            " FROM control.intake_connection(:case_id, :provider)"
        ),
        {"case_id": case_id, "provider": provider},
    )
    row = result.mappings().first()
    return IntakeConnection(**row) if row else None


async def approved_source(case: AsyncConnection, source_id: UUID) -> tuple[UUID, str] | None:
    """The case and address of a source, only while it is approved and not revoked."""
    result = await case.execute(
        text("SELECT case_id, url FROM control.approved_source(:source_id)"),
        {"source_id": source_id},
    )
    row = result.first()
    return (row.case_id, row.url) if row else None


async def added_events(
    evidence: AsyncConnection, source: IntakeConnection, key: str
) -> dict[int, UUID]:
    """The stored events of one file or page, by revision."""
    result = await evidence.execute(
        text(
            "SELECT revision, event_id FROM capture.events WHERE provider = :provider"
            " AND connection_id = :connection_id AND provider_event_id = :key"
        ),
        {"provider": source.provider, "connection_id": source.connection_id, "key": key},
    )
    return {row.revision: row.event_id for row in result}


async def has_receipt(evidence: AsyncConnection, receipt_id: UUID) -> bool:
    result = await evidence.execute(
        text("SELECT receipt_id FROM capture.receipts WHERE receipt_id = :receipt_id"),
        {"receipt_id": receipt_id},
    )
    return result.first() is not None


async def insert_artifact(
    evidence: AsyncConnection,
    event_id: UUID,
    kind: str,
    data: bytes,
    receipt_id: UUID | None = None,
) -> None:
    """A file of an event. If a receipt holds its bytes already, they are not stored twice."""
    await evidence.execute(
        text(
            "INSERT INTO capture.artifacts (artifact_id, event_id, kind, state, content,"
            " storage_ref, byte_length, sha256) VALUES (:artifact_id, :event_id, :kind,"
            " 'complete', :content, :ref, :length, :sha256)"
        ),
        {
            "artifact_id": uuid4(),
            "event_id": event_id,
            "kind": kind,
            "content": None if receipt_id else data,
            "ref": f"receipt:{receipt_id}" if receipt_id else None,
            "length": len(data),
            "sha256": hashlib.sha256(data).digest(),
        },
    )


async def lock_thread(evidence: AsyncConnection, connection_id: UUID, thread_ref: str) -> None:
    """Deliveries of one conversation take turns, so a message is stored and numbered once."""
    await evidence.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:name, 0))"),
        {"name": f"capture:{connection_id}:{thread_ref}"},
    )


async def insert_receipt(
    evidence: AsyncConnection,
    source: ConnectionInfo | IntakeConnection,
    auth_method: str,
    raw: bytes,
    wrapper: bytes | None,
    media_type: str = "application/json",
    receipt_id: UUID | None = None,
) -> UUID:
    """Store the exact bytes, or a projection together with the digest of its wrapper."""
    receipt_id = receipt_id or uuid4()
    await evidence.execute(
        text(
            "INSERT INTO capture.receipts (receipt_id, tenant_id, connection_id, provider,"
            " environment, auth_method, media_type, evidence_form, raw_bytes, wrapper_sha256,"
            " byte_length, sha256, collector_version)"
            " VALUES (:receipt_id, :tenant_id, :connection_id, :provider, :environment,"
            " :auth_method, :media_type, :form, :raw, :wrapper_sha256, :length, :sha256,"
            " :collector)"
        ),
        {
            "receipt_id": receipt_id,
            "tenant_id": source.tenant_id,
            "connection_id": source.connection_id,
            "provider": source.provider,
            "environment": source.environment,
            "auth_method": auth_method,
            "media_type": media_type,
            "form": "original" if wrapper is None else "filtered_projection",
            "raw": raw,
            "wrapper_sha256": None if wrapper is None else hashlib.sha256(wrapper).digest(),
            "length": len(raw),
            "sha256": hashlib.sha256(raw).digest(),
            "collector": COLLECTOR_VERSION,
        },
    )
    return receipt_id


async def insert_rejection(
    evidence: AsyncConnection,
    connection_id: UUID | None,
    provider: str,
    reason: str,
    body: bytes,
    receipt_id: UUID | None = None,
    element_path: str | None = None,
    detail: dict[str, bool] | None = None,
) -> None:
    """Record that something was refused: its size and digest, never what it said."""
    await evidence.execute(
        text(
            "INSERT INTO capture.rejections (rejection_id, connection_id, provider, reason,"
            " byte_length, sha256, receipt_id, element_path, detail)"
            " VALUES (:rejection_id, :connection_id, :provider, :reason, :length, :sha256,"
            " :receipt_id, :path, CAST(:detail AS jsonb))"
        ),
        {
            "rejection_id": uuid4(),
            "connection_id": connection_id,
            "provider": provider,
            "reason": reason,
            "length": len(body),
            "sha256": hashlib.sha256(body).digest(),
            "receipt_id": receipt_id,
            "path": element_path,
            "detail": json.dumps(detail or {}),
        },
    )


async def find_event(
    evidence: AsyncConnection, source: ConnectionInfo, event: NewEvent
) -> UUID | None:
    """The stored event with this provider key, whatever number its revision got."""
    result = await evidence.execute(
        text(
            "SELECT event_id FROM capture.events WHERE provider = :provider"
            " AND connection_id = :connection_id AND kind = :kind AND provider_event_id = :key"
        ),
        {
            "provider": source.provider,
            "connection_id": source.connection_id,
            "kind": event.kind,
            "key": event.provider_event_id,
        },
    )
    return result.scalar_one_or_none()


async def next_revision(
    evidence: AsyncConnection, source: ConnectionInfo | IntakeConnection, event: NewEvent
) -> int:
    """A message or a status is revision 1. Each edit or deletion is one higher, even if late."""
    if event.kind in ("message_received", "delivery_status", "outbound_intent", "outbound_result"):
        return 1
    result = await evidence.execute(
        text(
            "SELECT greatest(max(revision), 1) + 1 FROM capture.events"
            " WHERE connection_id = :connection_id AND provider_thread_ref = :thread_ref"
            " AND provider_message_ref = :message_ref AND direction = 'inbound'"
        ),
        {
            "connection_id": source.connection_id,
            "thread_ref": event.thread_ref,
            "message_ref": event.message_ref,
        },
    )
    return int(result.scalar_one())


async def insert_event(
    evidence: AsyncConnection,
    source: ConnectionInfo | IntakeConnection,
    receipt_id: UUID,
    path: str,
    body: bytes,
    event: NewEvent,
    route: RouteInfo,
    decoder_version: str,
    direction: str = "inbound",
    origin: str | None = None,
    revision: int | None = None,
) -> UUID:
    event_id = uuid4()
    inbound_origin = "simulation" if source.environment == "simulated" else "participant"
    await evidence.execute(
        text(
            "INSERT INTO capture.events (event_id, tenant_id, first_receipt_id, element_path,"
            " element_sha256, provider, connection_id, kind, provider_event_id, revision,"
            " provider_thread_ref, provider_message_ref, direction, origin, provider_time,"
            " route_id, case_id, engagement_id, canonical_text, text_sha256, decoder_version)"
            " VALUES (:event_id, :tenant_id, :receipt_id, :path, :element_sha256, :provider,"
            " :connection_id, :kind, :key, :revision, :thread_ref, :message_ref, :direction,"
            " :origin, :provider_time, :route_id, :case_id, :engagement_id, :text, :text_sha256,"
            " :decoder)"
        ),
        {
            "event_id": event_id,
            "tenant_id": source.tenant_id,
            "receipt_id": receipt_id,
            "path": path,
            "element_sha256": hashlib.sha256(body).digest(),
            "provider": source.provider,
            "connection_id": source.connection_id,
            "kind": event.kind,
            "key": event.provider_event_id,
            "revision": revision or await next_revision(evidence, source, event),
            "thread_ref": event.thread_ref,
            "message_ref": event.message_ref,
            "direction": direction,
            "origin": origin or inbound_origin,
            "provider_time": event.provider_time,
            "route_id": route.route_id,
            "case_id": route.case_id,
            "engagement_id": route.engagement_id,
            "text": event.text,
            "text_sha256": None
            if event.text is None
            else hashlib.sha256(event.text.encode()).digest(),
            "decoder": decoder_version,
        },
    )
    return event_id


async def insert_outbox(evidence: AsyncConnection, event_id: UUID) -> None:
    await evidence.execute(
        text(
            "INSERT INTO transport.outbox (event_id, work_kind)"
            " VALUES (:event_id, 'relay_to_case_db')"
        ),
        {"event_id": event_id},
    )


async def insert_delivery(
    evidence: AsyncConnection,
    source: ConnectionInfo | IntakeConnection,
    receipt_id: UUID,
    path: str,
    body: bytes,
    event_id: UUID,
) -> None:
    """Note this delivery of the event. The database compares its bytes with the first one."""
    await evidence.execute(
        text(
            "INSERT INTO capture.receipt_events (receipt_id, element_path, event_id, tenant_id,"
            " provider, connection_id, element_sha256)"
            " VALUES (:receipt_id, :path, :event_id, :tenant_id, :provider, :connection_id,"
            " :element_sha256)"
        ),
        {
            "receipt_id": receipt_id,
            "path": path,
            "event_id": event_id,
            "tenant_id": source.tenant_id,
            "provider": source.provider,
            "connection_id": source.connection_id,
            "element_sha256": hashlib.sha256(body).digest(),
        },
    )
