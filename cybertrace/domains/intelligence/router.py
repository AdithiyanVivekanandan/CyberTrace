from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from cybertrace.api.dependencies import CurrentCaller, IdempotencyKey, PageQuery, answer
from cybertrace.core.paging import Page
from cybertrace.domains.fields import Review
from cybertrace.domains.intelligence import dashboard
from cybertrace.domains.intelligence.schemas import (
    Assessment,
    Link,
    LinkReview,
    Match,
    NewRemark,
    Observation,
    ObservationFilter,
    ObservationReview,
    Profile,
    Remark,
    RemarkFilter,
    Span,
)

router = APIRouter(prefix="/cases/{case_id}", tags=["intelligence"])


@router.get("/observations")
async def list_observations(
    caller: CurrentCaller, case_id: UUID, wanted: Annotated[ObservationFilter, Query()]
) -> Page[Observation]:
    return await dashboard.list_observations(caller, case_id, wanted)


@router.get("/observations/{observation_id}/source")
async def list_spans(caller: CurrentCaller, case_id: UUID, observation_id: UUID) -> list[Span]:
    return await dashboard.list_spans(caller, case_id, observation_id)


@router.get("/observations/{observation_id}/cross-case-matches")
async def list_matches(caller: CurrentCaller, case_id: UUID, observation_id: UUID) -> list[Match]:
    """Only cases the caller is a member of. A supervisor sees every case of the organisation."""
    return await dashboard.list_matches(caller, case_id, observation_id)


@router.post("/observations/{observation_id}/reviews", status_code=201, response_model=Review)
async def review_observation(
    caller: CurrentCaller,
    case_id: UUID,
    observation_id: UUID,
    key: IdempotencyKey,
    review: ObservationReview,
) -> JSONResponse:
    return answer(await dashboard.review_observation(caller, case_id, observation_id, key, review))


@router.get("/links")
async def list_links(caller: CurrentCaller, case_id: UUID, page: PageQuery) -> Page[Link]:
    return await dashboard.list_links(caller, case_id, page)


@router.post("/links/{link_id}/reviews", status_code=201, response_model=Review)
async def review_link(
    caller: CurrentCaller,
    case_id: UUID,
    link_id: UUID,
    key: IdempotencyKey,
    review: LinkReview,
) -> JSONResponse:
    return answer(await dashboard.review_link(caller, case_id, link_id, key, review))


@router.get("/assessments")
async def list_assessments(
    caller: CurrentCaller, case_id: UUID, page: PageQuery
) -> Page[Assessment]:
    return await dashboard.list_assessments(caller, case_id, page)


@router.get("/accounts/{account_id}/profile")
async def get_profile(caller: CurrentCaller, case_id: UUID, account_id: UUID) -> Profile:
    return await dashboard.get_profile(caller, case_id, account_id)


@router.post("/remarks", status_code=201, response_model=Remark)
async def add_remark(
    caller: CurrentCaller, case_id: UUID, key: IdempotencyKey, new: NewRemark
) -> JSONResponse:
    return answer(await dashboard.add_remark(caller, case_id, key, new))


@router.get("/remarks")
async def list_remarks(
    caller: CurrentCaller, case_id: UUID, wanted: Annotated[RemarkFilter, Query()]
) -> Page[Remark]:
    return await dashboard.list_remarks(caller, case_id, wanted)
