"""Stores what is about to be sent, and what the platform answered, as evidence."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.capture import repo
from cybertrace.capture.repo import ConnectionInfo, RouteInfo
from cybertrace.connectors.base import ParsedEvent

COLLECTOR = "dispatcher-1"


async def record(
    evidence: AsyncConnection,
    source: ConnectionInfo,
    route: RouteInfo,
    event: ParsedEvent,
    origin: str,
    direction: str,
    raw: bytes,
) -> UUID:
    """raw is kept exactly. A repeat with the same event key finds the first record."""
    await repo.lock_thread(evidence, source.connection_id, event.thread_ref)
    if found := await repo.find_event(evidence, source, event):
        return found
    receipt_id = await repo.insert_receipt(evidence, source, "dispatcher", raw, None)
    event_id = await repo.insert_event(
        evidence, source, receipt_id, "", raw, event, route, COLLECTOR, direction, origin
    )
    await repo.insert_outbox(evidence, event_id)
    return event_id
