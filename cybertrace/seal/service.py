"""Seals new evidence into the hash chain, keeps the checkpoint current, and verifies both."""

import logging
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from cybertrace.core.logging import LogEvent
from cybertrace.seal import checkpoint
from cybertrace.seal.checkpoint import Checkpoint

logger = logging.getLogger(__name__)
BATCH = 500
UNSEALED = text(
    "SELECT kind, id FROM ("
    " SELECT 'receipt' AS kind, receipt_id AS id, received_at AS at, 1 AS rank"
    " FROM capture.receipts"
    " UNION ALL SELECT 'event', event_id, captured_at, 2 FROM capture.events"
    " UNION ALL SELECT 'artifact', artifact_id, captured_at, 3 FROM capture.artifacts"
    ") item WHERE NOT EXISTS (SELECT 1 FROM capture.manifest m"
    " WHERE m.item_kind = item.kind AND m.item_id = item.id)"
    " ORDER BY at, rank, id LIMIT :limit"
)


class SealEvent(LogEvent):
    CHECKPOINT_NOT_IN_CHAIN = "seal.checkpoint_not_in_chain"


@dataclass(frozen=True)
class Problem:
    """What the verifier found: broken_link, record_changed, record_missing and so on."""

    problem: str
    entry_seq: int | None
    item_kind: str | None
    item_id: object


async def seal(engine: AsyncEngine) -> int:
    """Seal the oldest unsealed records. Sealers take turns, so the chain cannot fork."""
    async with engine.begin() as connection:
        await connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('capture.manifest'))"))
        items = (await connection.execute(UNSEALED, {"limit": BATCH})).all()
        for kind, item_id in items:
            await connection.execute(
                text("SELECT capture.seal(:kind, :id)"), {"kind": kind, "id": item_id}
            )
    return len(items)


async def advance(engine: AsyncEngine, directory: Path) -> None:
    """Move the checkpoint to the head. It never goes back, and never past a changed chain."""
    old = checkpoint.read(directory)
    async with engine.connect() as connection:
        if old is not None:
            kept = await connection.execute(
                text(
                    "SELECT 1 FROM capture.manifest WHERE entry_seq = :seq"
                    " AND entry_hash = decode(:hash, 'hex')"
                ),
                {"seq": old.entry_seq, "hash": old.entry_hash},
            )
            if kept.first() is None:
                logger.error(SealEvent.CHECKPOINT_NOT_IN_CHAIN, extra={"seq": old.entry_seq})
                return
        head = (
            await connection.execute(
                text(
                    "SELECT entry_seq, encode(entry_hash, 'hex') FROM capture.manifest"
                    " ORDER BY entry_seq DESC LIMIT 1"
                )
            )
        ).first()
    if head:
        checkpoint.move_forward(directory, Checkpoint(head[0], head[1]))


async def verify(engine: AsyncEngine, directory: Path) -> list[Problem]:
    """Recompute the chain from the live records and compare it with the checkpoint."""
    kept = checkpoint.read(directory)
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT * FROM capture.verify_manifest(CAST(:seq AS bigint),"
                " decode(CAST(:hash AS text), 'hex'))"
            ),
            {
                "seq": kept.entry_seq if kept else None,
                "hash": kept.entry_hash if kept else None,
            },
        )
        problems = [Problem(*row) for row in rows]
        sealed = await connection.execute(text("SELECT 1 FROM capture.manifest LIMIT 1"))
        if kept is None and sealed.first() is not None:
            problems.append(Problem("no_checkpoint", None, None, None))
    return problems
