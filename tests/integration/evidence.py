"""Puts events into evidence_db directly, as the capture login, and runs the relay on them."""

import asyncio
import hashlib
from collections.abc import Awaitable, Callable, Mapping
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncEngine

from cybertrace.db.engines import process_pools
from cybertrace.db.logins import LOGINS, Database
from cybertrace.relay.service import Relay
from tests.conftest import PostgresServer, connect_login
from tests.integration.scene import Scene

CAPTURE = next(x for x in LOGINS if x.process == "capture" and x.database == Database.EVIDENCE)


def add_event(
    scene: Scene,
    text: str | None = "hello",
    kind: str = "message_received",
    origin: str = "simulation",
    direction: str = "inbound",
    message_ref: str | None = None,
    revision: int = 1,
    routed: bool = True,
) -> UUID:
    """One committed event with its receipt and outbox row. A new message by default."""
    receipt, event = uuid4(), uuid4()
    raw = str(event).encode()
    digest = None if text is None else hashlib.sha256(text.encode()).digest()
    with connect_login(scene.server, CAPTURE) as capture, capture.transaction():
        capture.execute(
            "INSERT INTO capture.receipts (receipt_id, tenant_id, connection_id, provider,"
            " environment, auth_method, media_type, raw_bytes, byte_length, sha256,"
            " collector_version) VALUES (%s, %s, %s, 'simulated', 'simulated', 'test',"
            " 'application/json', %s, %s, %s, 'test')",
            (
                receipt,
                scene.tenant_id,
                scene.connection_id,
                raw,
                len(raw),
                hashlib.sha256(raw).digest(),
            ),
        )
        capture.execute(
            "INSERT INTO capture.events (event_id, tenant_id, first_receipt_id, element_path,"
            " element_sha256, provider, connection_id, kind, provider_event_id, revision,"
            " provider_thread_ref, provider_message_ref, direction, origin, route_id, case_id,"
            " engagement_id, canonical_text, text_sha256, decoder_version)"
            " VALUES (%s, %s, %s, 'x', %s, 'simulated', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
            " %s, %s, %s, 'test')",
            (
                event,
                scene.tenant_id,
                receipt,
                hashlib.sha256(raw).digest(),
                scene.connection_id,
                kind,
                str(event),
                revision,
                scene.thread_ref if routed else None,
                message_ref or (str(event) if direction == "inbound" else None),
                direction,
                origin,
                scene.route_id if routed else None,
                scene.case_id,
                scene.engagement_id if routed else None,
                text,
                digest,
            ),
        )
        capture.execute(
            "INSERT INTO transport.outbox (event_id, work_kind) VALUES (%s, 'relay_to_case_db')",
            (event,),
        )
    return event


def with_engines[Result](
    server: PostgresServer,
    process: str,
    work: Callable[[Mapping[Database, AsyncEngine]], Awaitable[Result]],
) -> Result:
    """Run async code with the pools of one process."""

    async def run() -> Result:
        engines = process_pools(process, server.settings())
        try:
            return await work(engines)
        finally:
            for engine in engines.values():
                await engine.dispose()

    return asyncio.run(run())


def relay_all(server: PostgresServer) -> None:
    async def run(engines: Mapping[Database, AsyncEngine]) -> None:
        relay = Relay(engines)
        while await relay.run_once():
            pass

    with_engines(server, "relay", run)


def job_types(scene: Scene, event_id: UUID | None = None) -> list[str]:
    """The types of the jobs of this case, or of one event."""
    with scene.case_db() as admin:
        rows = admin.execute(
            "SELECT job_type FROM work.jobs WHERE case_id = %(case)s"
            " AND (%(event)s::text IS NULL OR payload ->> 'event_id' = %(event)s::text)"
            " ORDER BY created_at",
            {"case": scene.case_id, "event": str(event_id) if event_id else None},
        ).fetchall()
    return [row[0] for row in rows]
