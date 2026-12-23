"""The SQL behind the dashboard's conversation and proposal screens."""

import hashlib
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.paging import Page, PageRequest
from cybertrace.db.idempotency import RequestKey
from cybertrace.db.queries import read_page
from cybertrace.domains.conversations.history import SENT
from cybertrace.domains.conversations.schemas import (
    Proposal,
    ProposalFilter,
    ProposalReview,
    Thread,
)
from cybertrace.domains.fields import Review

THREADS = text(
    "SELECT t.thread_id, t.status, t.engagement_id, t.connection_id, c.environment,"
    " t.timeline_version, t.automation_hold, t.hold_reason FROM chat.threads t"
    " JOIN channel.connections c ON c.connection_id = t.connection_id"
    " WHERE t.case_id = :case_id ORDER BY t.thread_id LIMIT :limit OFFSET :offset"
)
# Our own message is shown only if it was, or may have been, sent.
TURNS = text(
    "SELECT t.turn_id, t.seq, t.event_id, t.event_kind, t.event_revision, t.direction, t.origin,"
    " t.supersedes_turn_id, t.captured_at, d.status AS dispatch_status,"
    " i.text_sha256 AS noted_sha256 FROM chat.turns t"
    " JOIN work.inbox i ON i.case_id = t.case_id AND i.event_id = t.event_id"
    " LEFT JOIN chat.dispatches d ON d.case_id = t.case_id AND d.intent_event_id = t.event_id"
    " WHERE t.case_id = :case_id AND t.thread_id = :thread_id"
    " AND (t.direction = 'inbound' OR d.status = ANY(:sent))"
    " ORDER BY t.seq LIMIT :limit OFFSET :offset"
)
# A held reply past its time can no longer be decided, so it is not listed as waiting.
PROPOSALS = text(
    "SELECT * FROM (SELECT proposal_id, CASE WHEN status = 'NEEDS_REVIEW' AND expires_at <= now()"
    " THEN 'EXPIRED' ELSE status END AS status, thread_id, action, reason_code, draft_text,"
    " encode(draft_sha256, 'hex') AS draft_sha256,"
    " ARRAY(SELECT jsonb_array_elements_text(coalesce(policy_result->'reasons', '[]'))) AS reasons,"
    " epoch, expires_at, created_at FROM chat.proposals WHERE case_id = :case_id) listed"
    " WHERE CAST(:status AS text) IS NULL OR status = :status"
    " ORDER BY created_at DESC, proposal_id LIMIT :limit OFFSET :offset"
)


class TurnRow(BaseModel):
    """A turn without its text, which is in the evidence database."""

    turn_id: UUID
    seq: int
    event_id: UUID
    event_kind: str
    event_revision: int
    direction: str
    origin: str
    supersedes_turn_id: UUID | None
    captured_at: datetime
    dispatch_status: str | None
    noted_sha256: bytes | None


async def list_threads(
    connection: AsyncConnection, case_id: UUID, page: PageRequest
) -> Page[Thread]:
    return await read_page(connection, THREADS, {"case_id": case_id}, page, Thread)


async def has_thread(connection: AsyncConnection, case_id: UUID, thread_id: UUID) -> bool | None:
    result = await connection.execute(
        text("SELECT true FROM chat.threads WHERE case_id = :case_id AND thread_id = :thread_id"),
        {"case_id": case_id, "thread_id": thread_id},
    )
    return result.scalar_one_or_none()


async def list_turns(
    connection: AsyncConnection, case_id: UUID, thread_id: UUID, page: PageRequest
) -> Page[TurnRow]:
    values = {"case_id": case_id, "thread_id": thread_id, "sent": list(SENT)}
    return await read_page(connection, TURNS, values, page, TurnRow)


async def list_proposals(
    connection: AsyncConnection, case_id: UUID, wanted: ProposalFilter
) -> Page[Proposal]:
    values = {"case_id": case_id, "status": wanted.status}
    return await read_page(connection, PROPOSALS, values, wanted, Proposal)


@dataclass(frozen=True)
class UnderReview:
    status: str
    thread_id: UUID
    draft_sha256: bytes | None
    epoch: int
    engagement_epoch: int
    timeline_version: int
    expired: bool


async def lock_proposal(
    connection: AsyncConnection, case_id: UUID, proposal_id: UUID
) -> UnderReview | None:
    """Locks the row, so that of two reviewers the second sees what the first decided."""
    result = await connection.execute(
        text(
            "SELECT p.status, p.thread_id, p.draft_sha256, p.epoch, e.epoch AS engagement_epoch,"
            " p.based_on_timeline_version AS timeline_version, p.expires_at <= now() AS expired"
            " FROM chat.proposals p JOIN control.engagements e"
            " ON e.engagement_id = p.engagement_id"
            " WHERE p.case_id = :case_id AND p.proposal_id = :proposal_id FOR UPDATE OF p"
        ),
        {"case_id": case_id, "proposal_id": proposal_id},
    )
    row = result.mappings().first()
    return UnderReview(**row) if row else None


async def record_review(
    connection: AsyncConnection,
    case_id: UUID,
    proposal_id: UUID,
    proposal: UnderReview,
    review: ProposalReview,
    reviewer_id: UUID,
    key: RequestKey,
    status: str,
) -> Review:
    """The review and the new status, in the caller's transaction."""
    review_id = uuid4()
    result = await connection.execute(
        text(
            "INSERT INTO chat.proposal_reviews (review_id, case_id, proposal_id, reviewer_id,"
            " decision, draft_sha256, epoch, timeline_version, idempotency_key, request_sha256,"
            " rationale) VALUES (:review_id, :case_id, :proposal_id, :reviewer_id, :decision,"
            " :draft_sha256, :epoch, :timeline_version, :key, :request_sha256, :rationale)"
            " RETURNING at"
        ),
        {
            "review_id": review_id,
            "case_id": case_id,
            "proposal_id": proposal_id,
            "reviewer_id": reviewer_id,
            "decision": review.decision,
            "draft_sha256": proposal.draft_sha256 or hashlib.sha256(b"").digest(),
            "epoch": proposal.epoch,
            "timeline_version": proposal.timeline_version,
            "key": f"{reviewer_id}:{key.key}",
            "request_sha256": key.request_sha256,
            "rationale": review.rationale,
        },
    )
    at = result.scalar_one()
    await connection.execute(
        text("UPDATE chat.proposals SET status = :status WHERE proposal_id = :proposal_id"),
        {"status": status, "proposal_id": proposal_id},
    )
    return Review(review_id=review_id, decision=review.decision, at=at)
