import json
from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from cybertrace.capture import repo
from cybertrace.capture.repo import ConnectionInfo, RouteInfo
from cybertrace.connectors.base import (
    Challenge,
    Connector,
    Element,
    MalformedDeliveryError,
    ParsedEvent,
    canonical,
)
from cybertrace.connectors.registry import Connectors
from cybertrace.db.logins import Database
from cybertrace.db.transactions import service_transaction


@dataclass(frozen=True)
class Accepted:
    element: Element
    event: ParsedEvent
    route: RouteInfo


@dataclass(frozen=True)
class Rejected:
    element: Element
    reason: str


class Capture:
    """Each method uses its own short transactions, and never one in each database at once."""

    def __init__(self, engines: Mapping[Database, AsyncEngine], connectors: Connectors) -> None:
        self.evidence = engines[Database.EVIDENCE]
        self.case = engines[Database.CASE]
        self.connectors = connectors

    async def find_connection(self, connection_id: UUID) -> ConnectionInfo | None:
        async with service_transaction(self.case) as case:
            return await repo.find_connection(case, connection_id)

    async def receive_webhook(self, reference: str, headers: Mapping[str, str], body: bytes) -> int:
        """Store one webhook delivery and return the HTTP status for the platform.

        2xx is returned only after the evidence is committed. Any exception means: send it again.
        """
        source = await self.find_webhook_connection(reference)
        connector = self.open(source)
        if source is None or connector is None:
            await self.reject(source, "unknown_connection", body)
            return 404
        if not connector.verify(headers, body):
            await self.reject(source, "bad_signature", body)
            return 401
        try:
            elements = connector.parse(body)
        except MalformedDeliveryError:
            await self.reject(source, "malformed", body)
            return 200  # Sending the same bytes again cannot help.
        await self.store(source, connector, connector.auth_method, body, elements)
        return 200

    async def answer_challenge(self, reference: str, query: Mapping[str, str]) -> Challenge | None:
        source = await self.find_webhook_connection(reference)
        connector = self.open(source)
        if source is None or connector is None or source.auth_state == "DISCONNECTED":
            await self.reject(source, "unknown_connection", b"")
            return None
        answer = connector.challenge(query)
        if answer is None:
            await self.reject(source, "bad_signature", b"")
        return answer

    def open(self, source: ConnectionInfo | None) -> Connector | None:
        if source is None:
            return None
        return self.connectors.open(source.provider, source.secret_ref, source.account_ref)

    async def find_webhook_connection(self, reference: str) -> ConnectionInfo | None:
        try:
            source = await self.find_connection(UUID(reference))
        except ValueError:
            return None
        return source if source and source.receive_mode in ("webhook", "fixture") else None

    async def reject(
        self, source: ConnectionInfo | None, reason: str, body: bytes, truncated: bool = False
    ) -> None:
        async with self.evidence.begin() as evidence:
            await repo.insert_rejection(
                evidence,
                source.connection_id if source else None,
                source.provider if source else "unknown",
                reason,
                body,
                detail={"truncated": True} if truncated else None,
            )

    async def store(
        self,
        source: ConnectionInfo,
        connector: Connector,
        auth_method: str,
        body: bytes,
        elements: list[Element],
    ) -> None:
        """Commit a verified delivery: the evidence in scope, and a note of everything else."""
        accepted, rejected = await self.sort(source, elements)
        async with self.evidence.begin() as evidence:
            # Sorted, so that two deliveries cannot each wait for the other.
            for thread_ref in sorted({item.event.thread_ref for item in accepted}):
                await repo.lock_thread(evidence, source.connection_id, thread_ref)
            receipt_id = None
            if accepted:
                raw, wrapper = (projection(accepted), body) if rejected else (body, None)
                receipt_id = await repo.insert_receipt(evidence, source, auth_method, raw, wrapper)
            for refused in rejected:
                await repo.insert_rejection(
                    evidence,
                    source.connection_id,
                    source.provider,
                    refused.reason,
                    refused.element.body,
                    receipt_id,
                    refused.element.path,
                )
            for item in accepted:
                if receipt_id is None:
                    raise AssertionError("accepted elements always have a receipt")
                path, element = item.element.path, item.element.body
                event_id = await repo.find_event(evidence, source, item.event)
                if event_id is None:
                    # A delivery status is the platform speaking about our message.
                    status = item.event.kind == "delivery_status"
                    event_id = await repo.insert_event(
                        evidence,
                        source,
                        receipt_id,
                        path,
                        element,
                        item.event,
                        item.route,
                        connector.decoder_version,
                        "none" if status else "inbound",
                        "system" if status else None,
                    )
                    await repo.insert_outbox(evidence, event_id)
                await repo.insert_delivery(evidence, source, receipt_id, path, element, event_id)

    async def sort(
        self, source: ConnectionInfo, elements: list[Element]
    ) -> tuple[list[Accepted], list[Rejected]]:
        """Decide for each element whether it belongs to a case. The database decides, by route."""
        accepted: list[Accepted] = []
        rejected: list[Rejected] = []
        async with service_transaction(self.case) as case:
            for element in elements:
                if element.event is None:
                    rejected.append(Rejected(element, element.refusal))
                    continue
                key = (source.connection_id, element.event.thread_ref)
                route = await repo.find_route(case, *key)
                if route and source.auth_state != "DISCONNECTED":
                    accepted.append(Accepted(element, element.event, route))
                elif route or await repo.had_route(case, *key):
                    rejected.append(Rejected(element, "route_revoked"))
                else:
                    rejected.append(Rejected(element, "unrouted_thread"))
        return accepted, rejected

    async def poll_cursor(self, connection_id: UUID) -> str | None:
        async with service_transaction(self.case) as case:
            return await repo.poll_cursor(case, connection_id)

    async def move_poll_cursor(self, connection_id: UUID, cursor: str) -> None:
        async with service_transaction(self.case) as case:
            await repo.move_poll_cursor(case, connection_id, cursor)


def projection(accepted: list[Accepted]) -> bytes:
    """Only the elements in scope, each with its place in the delivery."""
    elements = [
        {"path": item.element.path, "element": json.loads(item.element.body)} for item in accepted
    ]
    return canonical({"elements": elements})
