"""Membership is checked in case_db first: the evidence functions trust the case they are given.

No case_db transaction is open while evidence_db is read.
"""

from collections.abc import Mapping
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from cybertrace.core.errors import AppError
from cybertrace.domains.auth.service import Caller
from cybertrace.domains.cases import service as cases
from cybertrace.domains.evidence import repo
from cybertrace.domains.evidence.repo import Stored
from cybertrace.domains.evidence.schemas import Event
from cybertrace.evidence.reader import record_mismatch


def actor(caller: Caller) -> str:
    return f"user:{caller.me.user_id}"


async def checked_events(
    caller: Caller,
    evidence: AsyncEngine,
    case_id: UUID,
    expected: Mapping[UUID, bytes | None],
) -> Mapping[UUID, Stored]:
    """These events of a case the caller may read. expected holds the digests that case_db noted.

    An event whose text no longer matches comes back without its text and is reported.
    """
    if not expected:
        return {}
    found = await repo.events(evidence, case_id, list(expected), actor(caller))
    checked: dict[UUID, Stored] = {}
    changed: list[UUID] = []
    for event_id, stored in found.items():
        if stored.integrity_ok and stored.text_sha256 == expected[event_id]:
            checked[event_id] = stored
        else:
            changed.append(event_id)
            checked[event_id] = Stored(
                event_id, None, None, stored.captured_at, False, stored.receipt_id
            )
    if changed:
        async with caller.case_transaction(case_id) as case:
            await record_mismatch(case, case_id, changed)
    return checked


async def get_event(caller: Caller, evidence: AsyncEngine, case_id: UUID, event_id: UUID) -> Event:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        noted = cases.found(await repo.recorded(connection, case_id, event_id))
    found = await checked_events(caller, evidence, case_id, {event_id: noted.text_sha256})
    stored = cases.found(found.get(event_id))
    return Event(
        event_id=event_id,
        revision=noted.revision,
        text=stored.canonical_text,
        text_sha256=None if stored.text_sha256 is None else stored.text_sha256.hex(),
        captured_at=stored.captured_at,
        integrity_ok=stored.integrity_ok,
        receipt_id=stored.receipt_id,
    )


async def get_receipt(
    caller: Caller, evidence: AsyncEngine, case_id: UUID, receipt_id: UUID
) -> bytes:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
    raw = await repo.receipt(evidence, case_id, receipt_id, actor(caller))
    if raw is None:
        raise AppError("NOT_FOUND", "Not found.")
    return raw
