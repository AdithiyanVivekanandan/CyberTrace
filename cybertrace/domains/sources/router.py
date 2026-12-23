from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from cybertrace.api.dependencies import CurrentCaller, IdempotencyKey, PageQuery, answer
from cybertrace.core.paging import Page
from cybertrace.domains.sources import service
from cybertrace.domains.sources.schemas import NewSource, Source

router = APIRouter(prefix="/cases/{case_id}/sources", tags=["sources"])


@router.get("")
async def list_sources(caller: CurrentCaller, case_id: UUID, page: PageQuery) -> Page[Source]:
    return await service.list_sources(caller, case_id, page)


@router.post("", status_code=201, response_model=Source)
async def request_source(
    caller: CurrentCaller, case_id: UUID, key: IdempotencyKey, new: NewSource
) -> JSONResponse:
    return answer(await service.request_source(caller, case_id, key, new))


@router.post("/{source_id}/approve", response_model=Source)
async def approve_source(
    caller: CurrentCaller, case_id: UUID, source_id: UUID, key: IdempotencyKey
) -> JSONResponse:
    return answer(await service.approve(caller, case_id, source_id, key))


@router.post("/{source_id}/revoke", response_model=Source)
async def revoke_source(
    caller: CurrentCaller, case_id: UUID, source_id: UUID, key: IdempotencyKey
) -> JSONResponse:
    return answer(await service.revoke(caller, case_id, source_id, key))
