"""Makes evidence of a file that was uploaded or a page that was fetched.

The exact bytes and their digest are committed first. Only then are they parsed, in a child
process, and the text is committed as a second step. No transaction is open in between.
"""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from cybertrace.capture import repo
from cybertrace.capture.fetch import Fetcher
from cybertrace.capture.parsing import Kind, Refused, read_pages
from cybertrace.capture.repo import AddedEvent, IntakeConnection, RouteInfo
from cybertrace.db.logins import Database
from cybertrace.db.transactions import service_transaction

DECODER_VERSION = "intake-1"
PDF_MAGIC = b"%PDF-"
FILE, TEXT = 1, 2  # Revisions of an uploaded document: the file, then the text read from it.


@dataclass(frozen=True)
class Stored:
    event_id: UUID
    text_event_id: UUID | None
    pages: int | None


@dataclass(frozen=True)
class Delivery:
    """One stored original: where it came from, its bytes and its receipt."""

    source: IntakeConnection
    case_id: UUID
    key: str
    data: bytes
    receipt_id: UUID


class Intake:
    def __init__(self, engines: Mapping[Database, AsyncEngine], fetcher: Fetcher) -> None:
        self.evidence = engines[Database.EVIDENCE]
        self.case = engines[Database.CASE]
        self.fetcher = fetcher

    async def upload(self, case_id: UUID, data: bytes) -> Stored:
        """A PDF, whatever its name said. The same file again gets the first answer."""
        source = await self.connection(case_id, "upload")
        if not data.startswith(PDF_MAGIC):
            await self.reject(source, "malformed", data)
            raise Refused("NOT_A_PDF")
        key = f"{case_id}:{hashlib.sha256(data).hexdigest()}"
        async with self.evidence.begin() as evidence:
            found = await repo.added_events(evidence, source, key)
        if found:
            return known(found)
        delivery = await self.keep(source, case_id, key, data, "application/pdf", "session")
        pages: list[str] | None = None
        refusal: Refused | None = None
        try:
            pages = await read_pages("pdf", data)
        except Refused as refused:
            refusal = refused
        stored = await self.add_document(delivery, pages)
        if refusal:
            refusal.event_id = stored.event_id
            raise refusal
        return stored

    async def add_document(self, delivery: Delivery, pages: list[str] | None) -> Stored:
        """The file as one revision and, if it could be read, its text as the next one."""
        async with self.evidence.begin() as evidence:
            source = delivery.source
            await repo.lock_thread(evidence, source.connection_id, delivery.key)
            found = await repo.added_events(evidence, source, delivery.key)
            if found:
                return known(found)
            text_id = None
            if pages is not None:
                # Stored first, so it reaches the case before the job that reads it is made.
                text = AddedEvent("document_uploaded", delivery.key, None, "\f".join(pages))
                text_id = await add_event(evidence, delivery, "/text", text, "system", TEXT)
            file = AddedEvent("document_uploaded", delivery.key, None, None)
            event_id = await add_event(evidence, delivery, "/file", file, "investigator", FILE)
            await repo.insert_artifact(
                evidence, event_id, "document", delivery.data, delivery.receipt_id
            )
        return Stored(event_id, text_id, None if pages is None else len(pages))

    async def fetch_source(self, source_id: UUID) -> Stored:
        """An approved page as evidence. The address comes from case_db, never from the caller."""
        case_id, url = await self.approval(source_id)
        body = await self.fetcher.fetch(url)
        await self.approval(source_id)  # It may have been revoked while the page came.
        source = await self.connection(case_id, "website")
        if body.startswith(PDF_MAGIC) or b"\x00" in body:
            await self.reject(source, "malformed", body)
            raise Refused("NOT_A_PAGE")
        key = f"{source_id}:{hashlib.sha256(body).hexdigest()}"
        async with self.evidence.begin() as evidence:
            found = await repo.added_events(evidence, source, key)
        if found:
            return Stored(found[FILE], None, None)
        delivery = await self.keep(source, case_id, key, body, media_type(body), "fetch")
        text: str | None = None
        refusal: Refused | None = None
        try:
            kind: Kind = "html" if media_type(body) == "text/html" else "plain"
            text = (await read_pages(kind, body))[0]
        except Refused as refused:
            refusal = refused
        stored = await self.add_page(delivery, source_id, text)
        if refusal:
            refusal.event_id = stored.event_id
            raise refusal
        return stored

    async def add_page(self, delivery: Delivery, source_id: UUID, text: str | None) -> Stored:
        """The page as one event. Without text, it is kept and no agent gets a job."""
        async with self.evidence.begin() as evidence:
            source = delivery.source
            await repo.lock_thread(evidence, source.connection_id, delivery.key)
            found = await repo.added_events(evidence, source, delivery.key)
            if found:
                return Stored(found[FILE], None, None)
            # The message reference says which source the page came from.
            snapshot = AddedEvent("page_snapshot", delivery.key, str(source_id), text)
            event_id = await add_event(evidence, delivery, "/page", snapshot, "system", FILE)
            await repo.insert_artifact(
                evidence, event_id, "html_snapshot", delivery.data, delivery.receipt_id
            )
        return Stored(event_id, None if text is None else event_id, None)

    async def connection(self, case_id: UUID, provider: str) -> IntakeConnection:
        async with service_transaction(self.case) as case:
            found = await repo.intake_connection(case, case_id, provider)
        if found is None:
            raise Refused("NO_CASE")
        return found

    async def approval(self, source_id: UUID) -> tuple[UUID, str]:
        async with service_transaction(self.case) as case:
            found = await repo.approved_source(case, source_id)
        if found is None:
            raise Refused("NOT_APPROVED")
        return found

    async def keep(
        self,
        source: IntakeConnection,
        case_id: UUID,
        key: str,
        data: bytes,
        media: str,
        auth_method: str,
    ) -> Delivery:
        """Commit the original and its digest, before anything looks inside.

        The receipt's ID follows from the connection and the key, and the key names the case or
        source and the digest. So a retry finds its own receipt, and no other case can.
        """
        receipt_id = uuid5(NAMESPACE_URL, f"capture:{source.connection_id}:{key}")
        async with self.evidence.begin() as evidence:
            await repo.lock_thread(evidence, source.connection_id, key)
            if not await repo.has_receipt(evidence, receipt_id):
                await repo.insert_receipt(
                    evidence, source, auth_method, data, None, media, receipt_id
                )
        return Delivery(source, case_id, key, data, receipt_id)

    async def reject(self, source: IntakeConnection, reason: str, data: bytes) -> None:
        """Note the size and digest of what was refused. Its bytes are not kept."""
        async with self.evidence.begin() as evidence:
            await repo.insert_rejection(
                evidence, source.connection_id, source.provider, reason, data
            )


async def add_event(
    evidence: AsyncConnection,
    delivery: Delivery,
    path: str,
    event: AddedEvent,
    origin: str,
    revision: int,
) -> UUID:
    source = delivery.source
    event_id = await repo.insert_event(
        evidence,
        source,
        delivery.receipt_id,
        path,
        delivery.data,
        event,
        RouteInfo(None, delivery.case_id, None),
        DECODER_VERSION,
        "none",
        origin,
        revision,
    )
    await repo.insert_outbox(evidence, event_id)
    await repo.insert_delivery(evidence, source, delivery.receipt_id, path, delivery.data, event_id)
    return event_id


def known(found: dict[int, UUID]) -> Stored:
    """The answer for a file that is stored already. Without text, it could not be read."""
    if TEXT not in found:
        raise Refused("UNREADABLE", event_id=found[FILE])
    return Stored(found[FILE], found[TEXT], None)


def media_type(body: bytes) -> str:
    """Decided by what the page holds, not by what the server called it."""
    return "text/html" if body.lstrip().startswith(b"<") else "text/plain"
