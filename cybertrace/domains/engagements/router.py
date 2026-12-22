from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from cybertrace.api.dependencies import CurrentCaller, IdempotencyKey, PageQuery, answer
from cybertrace.core.paging import Page
from cybertrace.domains.engagements import service
from cybertrace.domains.engagements.schemas import (
    Engagement,
    EngagementCommand,
    EngagementStatus,
    NewEngagement,
    NewRoute,
    Route,
)

router = APIRouter(prefix="/cases/{case_id}/engagements", tags=["engagements"])


@router.get("")
async def list_engagements(
    caller: CurrentCaller, case_id: UUID, page: PageQuery
) -> Page[Engagement]:
    return await service.list_engagements(caller, case_id, page)


@router.post("", status_code=201, response_model=Engagement)
async def create_engagement(
    caller: CurrentCaller, case_id: UUID, key: IdempotencyKey, new: NewEngagement
) -> JSONResponse:
    return answer(await service.create_engagement(caller, case_id, key, new))


@router.post("/{engagement_id}/commands", response_model=EngagementStatus)
async def run_command(
    caller: CurrentCaller,
    case_id: UUID,
    engagement_id: UUID,
    key: IdempotencyKey,
    command: EngagementCommand,
) -> JSONResponse:
    """Approve and terminate are for the lead. The answer holds the new mode and epoch."""
    return answer(await service.run_command(caller, case_id, engagement_id, key, command))


@router.post("/{engagement_id}/routes", status_code=201, response_model=Route)
async def create_route(
    caller: CurrentCaller, case_id: UUID, engagement_id: UUID, key: IdempotencyKey, new: NewRoute
) -> JSONResponse:
    return answer(await service.create_route(caller, case_id, engagement_id, key, new))
