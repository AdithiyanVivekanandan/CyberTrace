from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from cybertrace.api.dependencies import (
    CurrentCaller,
    EvidenceEngine,
    IdempotencyKey,
    PageQuery,
    answer,
)
from cybertrace.core.paging import Page
from cybertrace.domains.conversations import dashboard
from cybertrace.domains.conversations.schemas import (
    Proposal,
    ProposalFilter,
    ProposalReview,
    Thread,
    Turn,
)
from cybertrace.domains.fields import Review

router = APIRouter(prefix="/cases/{case_id}", tags=["conversations"])


@router.get("/threads")
async def list_threads(caller: CurrentCaller, case_id: UUID, page: PageQuery) -> Page[Thread]:
    return await dashboard.list_threads(caller, case_id, page)


@router.get("/threads/{thread_id}/turns")
async def list_turns(
    caller: CurrentCaller,
    evidence: EvidenceEngine,
    case_id: UUID,
    thread_id: UUID,
    page: PageQuery,
) -> Page[Turn]:
    """Oldest first. Every text shown is in the custody record."""
    return await dashboard.list_turns(caller, evidence, case_id, thread_id, page)


@router.get("/proposals")
async def list_proposals(
    caller: CurrentCaller, case_id: UUID, wanted: Annotated[ProposalFilter, Query()]
) -> Page[Proposal]:
    """Newest first. status=NEEDS_REVIEW lists what waits for a person."""
    return await dashboard.list_proposals(caller, case_id, wanted)


@router.post("/proposals/{proposal_id}/reviews", status_code=201, response_model=Review)
async def review_proposal(
    caller: CurrentCaller,
    case_id: UUID,
    proposal_id: UUID,
    key: IdempotencyKey,
    review: ProposalReview,
) -> JSONResponse:
    return answer(await dashboard.review_proposal(caller, case_id, proposal_id, key, review))
