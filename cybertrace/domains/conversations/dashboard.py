"""What an investigator sees of the conversations, and their decision on a held reply."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from cybertrace.core.errors import AppError
from cybertrace.core.paging import Page, PageRequest
from cybertrace.db import audit
from cybertrace.db.idempotency import Reply, RequestKey, run_once
from cybertrace.domains.auth.service import Caller
from cybertrace.domains.cases import service as cases
from cybertrace.domains.conversations import dashboard_repo as repo
from cybertrace.domains.conversations.dashboard_repo import TurnRow, UnderReview
from cybertrace.domains.conversations.schemas import (
    Proposal,
    ProposalFilter,
    ProposalReview,
    Thread,
    Turn,
)
from cybertrace.domains.evidence import service as evidence_service
from cybertrace.domains.evidence.repo import Stored


async def list_threads(caller: Caller, case_id: UUID, page: PageRequest) -> Page[Thread]:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        return await repo.list_threads(connection, case_id, page)


async def list_turns(
    caller: Caller, evidence: AsyncEngine, case_id: UUID, thread_id: UUID, page: PageRequest
) -> Page[Turn]:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        cases.found(await repo.has_thread(connection, case_id, thread_id))
        rows = await repo.list_turns(connection, case_id, thread_id, page)
    noted = {row.event_id: row.noted_sha256 for row in rows.items}
    stored = await evidence_service.checked_events(caller, evidence, case_id, noted)
    items = [turn(row, stored.get(row.event_id)) for row in rows.items]
    return Page[Turn](items=items, next_offset=rows.next_offset)


def turn(row: TurnRow, stored: Stored | None) -> Turn:
    return Turn.model_validate(
        row.model_dump(exclude={"noted_sha256"})
        | {
            "text": stored.canonical_text if stored else None,
            "integrity_ok": stored.integrity_ok if stored else False,
        }
    )


async def list_proposals(caller: Caller, case_id: UUID, wanted: ProposalFilter) -> Page[Proposal]:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        return await repo.list_proposals(connection, case_id, wanted)


async def review_proposal(
    caller: Caller, case_id: UUID, proposal_id: UUID, key: RequestKey, review: ProposalReview
) -> Reply:
    """An approved draft is sent by the dispatcher, through the same gate as every other."""
    async with caller.case_transaction(case_id) as connection:
        await cases.writable_case(connection, case_id)

        async def work() -> Reply:
            proposal = cases.found(await repo.lock_proposal(connection, case_id, proposal_id))
            check_reviewable(proposal, review)
            status = "ALLOWED" if review.decision == "approve" else "REJECTED"
            recorded = await repo.record_review(
                connection,
                case_id,
                proposal_id,
                proposal,
                review,
                caller.me.user_id,
                key,
                status,
            )
            await announce(connection, case_id, proposal_id, status)
            return Reply.of(201, recorded)

        return await run_once(connection, caller.me.user_id, "proposal.review", key, work)


def check_reviewable(proposal: UnderReview, review: ProposalReview) -> None:
    """Only a held reply that still is what the reviewer saw can be decided."""
    if proposal.status in ("ALLOWED", "REJECTED"):
        raise AppError("CONFLICT", "This reply has already been decided.")
    if proposal.status in ("STALE", "EXPIRED") or proposal.expired:
        raise AppError("STALE_PROPOSAL", "This reply is out of date.")
    if proposal.status != "NEEDS_REVIEW":
        raise AppError("INVALID_TRANSITION", "This reply cannot be reviewed.")
    if not review.expected_epoch == proposal.epoch == proposal.engagement_epoch:
        raise AppError("EPOCH_CONFLICT", "This engagement changed. Reload and try again.")
    seen = None if proposal.draft_sha256 is None else proposal.draft_sha256.hex()
    if review.draft_sha256 != seen:
        raise AppError("STALE_PROPOSAL", "The draft is not the one that was shown.")


async def announce(
    connection: AsyncConnection, case_id: UUID, proposal_id: UUID, status: str
) -> None:
    await audit.log(connection, case_id, "proposal.review", "proposal", proposal_id)
    await audit.emit(
        connection,
        case_id,
        "proposal.updated",
        {"proposal_id": str(proposal_id), "status": status},
    )
