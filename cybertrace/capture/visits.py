"""Stores what the browser saw: snapshots, screenshots and the reply to an enquiry."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.capture import repo
from cybertrace.capture.repo import AddedEvent, ConnectionInfo, RouteInfo
from cybertrace.core.browser import Visit

COLLECTOR = "browser-1"


async def record(
    evidence: AsyncConnection,
    source: ConnectionInfo,
    route: RouteInfo,
    thread_ref: str,
    key: str,
    visit: Visit,
) -> None:
    """Snapshots first, then the reply. A repeat with the same key stores nothing."""
    await repo.lock_thread(evidence, source.connection_id, thread_ref)
    for number, snapshot in enumerate(visit.snapshots, start=1):
        page = AddedEvent("page_snapshot", f"{key}:page:{number}", None, snapshot.text, thread_ref)
        html = snapshot.html.encode()
        stored = await add(evidence, source, route, page, html, "text/html", "none", "system")
        if stored:
            event_id, receipt_id = stored
            await repo.insert_artifact(evidence, event_id, "html_snapshot", html, receipt_id)
            await repo.insert_artifact(evidence, event_id, "screenshot", snapshot.screenshot)
    if visit.reply:
        reply = AddedEvent(
            "web_reply_received", f"{key}:reply", f"{key}:reply", visit.reply, thread_ref
        )
        raw = visit.reply.encode()
        await add(evidence, source, route, reply, raw, "text/plain", "inbound", "participant")


async def add(
    evidence: AsyncConnection,
    source: ConnectionInfo,
    route: RouteInfo,
    event: AddedEvent,
    raw: bytes,
    media_type: str,
    direction: str,
    origin: str,
) -> tuple[UUID, UUID] | None:
    """The new event and its receipt, or None if it is stored already."""
    if await repo.find_event(evidence, source, event):
        return None
    receipt_id = await repo.insert_receipt(evidence, source, "browser", raw, None, media_type)
    event_id = await repo.insert_event(
        evidence, source, receipt_id, "", raw, event, route, COLLECTOR, direction, origin, 1
    )
    await repo.insert_outbox(evidence, event_id)
    return event_id, receipt_id
