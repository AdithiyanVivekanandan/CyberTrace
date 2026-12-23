from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from cybertrace.api.dependencies import CurrentCaller, IdempotencyKey, PageQuery, answer
from cybertrace.core.paging import Page
from cybertrace.domains.dispatch import service
from cybertrace.domains.dispatch.schemas import Dispatch, ManualReply, Reconciliation

router = APIRouter(prefix="/cases/{case_id}", tags=["dispatch"])


@router.get("/dispatches")
async def list_dispatches(caller: CurrentCaller, case_id: UUID, page: PageQuery) -> Page[Dispatch]:
    return await service.list_dispatches(caller, case_id, page)


@router.post("/threads/{thread_id}/manual-replies", status_code=202, response_model=Dispatch)
async def send_by_hand(
    caller: CurrentCaller,
    case_id: UUID,
    thread_id: UUID,
    key: IdempotencyKey,
    reply: ManualReply,
) -> JSONResponse:
    """Queues the message. It passes the same gate as the agent's replies."""
    return answer(await service.send_by_hand(caller, case_id, thread_id, key, reply))


@router.post("/dispatches/{dispatch_id}/reconcile", response_model=Dispatch)
async def reconcile(
    caller: CurrentCaller,
    case_id: UUID,
    dispatch_id: UUID,
    key: IdempotencyKey,
    found: Reconciliation,
) -> JSONResponse:
    return answer(await service.reconcile(caller, case_id, dispatch_id, key, found))
