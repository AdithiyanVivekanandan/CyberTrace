"""Sends each live update of a case once and in order.

audit.emit numbers the updates of a case one at a time and holds the number until its transaction
commits, so a lower number can never appear after a higher one has been read. The database is
polled in short transactions; none is open while waiting.
"""

import asyncio
import json
import logging
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from uuid import UUID

from cybertrace_contracts.api import LiveUpdate
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine

from cybertrace.core.errors import AppError
from cybertrace.core.logging import LogEvent
from cybertrace.db.transactions import case_transaction, service_transaction
from cybertrace.domains.cases import service as cases
from cybertrace.domains.stream import repo
from cybertrace.domains.stream.repo import Row

logger = logging.getLogger(__name__)
POLL_S = 1.0
HEARTBEAT_S = 15.0
MAX_AGE_S = 300.0  # The browser then reconnects, and logs in again if it has to.
MAX_PER_USER = 5
BATCH = 100


class StreamEvent(LogEvent):
    BAD_UPDATE = "stream.update_outside_contract"


class Slots:
    """How many streams each user has open in this process."""

    def __init__(self) -> None:
        self.open: Counter[UUID] = Counter()

    @contextmanager
    def hold(self, user_id: UUID) -> Iterator[None]:
        if self.open[user_id] >= MAX_PER_USER:
            raise AppError("TOO_MANY_ATTEMPTS", "Close another tab of the dashboard first.")
        self.open[user_id] += 1
        try:
            yield
        finally:
            self.open[user_id] -= 1
            if not self.open[user_id]:
                del self.open[user_id]


async def watcher(engine: AsyncEngine, token_sha256: bytes) -> UUID:
    """The logged-in user. Not the usual login check, which starts the idle time again: a stream
    reconnects by itself, so an unattended screen would never log out.
    """
    async with service_transaction(engine) as connection:
        user_id = await repo.peek_user(connection, token_sha256)
    if user_id is None:
        raise AppError("NOT_AUTHENTICATED", "Log in to continue.")
    return user_id


async def start_after(
    engine: AsyncEngine, user_id: UUID, case_id: UUID, last_event_id: str | None
) -> int:
    """The number to continue after. Without Last-Event-ID only what happens from now on."""
    async with case_transaction(engine, user_id, case_id) as connection:
        await cases.readable_case(connection, case_id)
        newest = await repo.last_seq(connection, case_id)
    if last_event_id is None:
        return newest
    valid = last_event_id.isascii() and last_event_id.isdigit() and len(last_event_id) < 19
    if not valid:
        raise AppError("VALIDATION_FAILED", "Last-Event-ID is not a number.")
    if int(last_event_id) > newest:
        raise AppError("CONFLICT", "Reload: these updates are not the ones you have seen.")
    return int(last_event_id)


async def poll(
    engine: AsyncEngine, token_sha256: bytes, case_id: UUID, seq: int
) -> list[Row] | None:
    """None once the session has ended or the user has lost the case."""
    try:
        user_id = await watcher(engine, token_sha256)
    except AppError:
        return None
    async with case_transaction(engine, user_id, case_id) as connection:
        try:
            await cases.readable_case(connection, case_id)
        except AppError:
            return None
        return await repo.after(connection, case_id, seq, BATCH)


def frame(case_id: UUID, row: Row) -> str | None:
    """One server-sent event, or None for an update that does not fit the contract."""
    update = {
        "schema_version": "1",
        "case_id": str(case_id),
        "seq": row.seq,
        "at": row.at.isoformat(),
        "event_type": row.event_type,
        "payload": row.payload,
    }
    try:
        body = LiveUpdate.model_validate_json(json.dumps(update))
    except ValidationError:
        logger.error(StreamEvent.BAD_UPDATE, extra={"case_id": case_id})
        return None
    return f"id: {row.seq}\nevent: {row.event_type}\ndata: {body.model_dump_json()}\n\n"


async def updates(
    engine: AsyncEngine, token_sha256: bytes, case_id: UUID, seq: int
) -> AsyncIterator[str]:
    """Ends when the stream is old, when access is gone, or if an update is missing."""
    loop = asyncio.get_running_loop()
    started = beat = loop.time()
    # The position comes first. A browser that has one resumes there even if nothing was sent.
    yield f": connected\nid: {seq}\n\n"
    while loop.time() - started < MAX_AGE_S:
        rows = await poll(engine, token_sha256, case_id, seq)
        if rows is None or (rows and rows[0].seq != seq + 1):
            return  # The client reloads over REST.
        for row in rows:
            if sent := frame(case_id, row):
                yield sent
            seq = row.seq
        if rows:
            beat = loop.time()
        elif loop.time() - beat >= HEARTBEAT_S:
            yield ": waiting\n\n"
            beat = loop.time()
        if len(rows) < BATCH:
            await asyncio.sleep(POLL_S)
