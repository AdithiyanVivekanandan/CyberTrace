from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from cybertrace.api.dependencies import CurrentCaller, IdempotencyKey, PageQuery, answer
from cybertrace.core.paging import Page
from cybertrace.domains.connections import service
from cybertrace.domains.connections.schemas import Connection, ConnectionDetail, NewConnection

router = APIRouter(prefix="/connections", tags=["connections"])


@router.get("")
async def list_connections(caller: CurrentCaller, page: PageQuery) -> Page[Connection]:
    return await service.list_connections(caller, page)


@router.get("/{connection_id}")
async def read_connection(caller: CurrentCaller, connection_id: UUID) -> ConnectionDetail:
    """The connection status: what works, what each platform allows and the latest checks."""
    return await service.read_connection(caller, connection_id)


@router.post("", status_code=201, response_model=Connection)
async def create_connection(
    caller: CurrentCaller, key: IdempotencyKey, new: NewConnection
) -> JSONResponse:
    return answer(await service.create_connection(caller, key, new))


@router.post("/{connection_id}/verify", response_model=Connection)
async def verify_connection(
    caller: CurrentCaller, connection_id: UUID, key: IdempotencyKey
) -> JSONResponse:
    """Ask for a new check. The state stays PENDING_APPROVAL until the platform has answered."""
    return answer(await service.verify_connection(caller, connection_id, key))


@router.post("/{connection_id}/disconnect", response_model=Connection)
async def disconnect_connection(
    caller: CurrentCaller, connection_id: UUID, key: IdempotencyKey
) -> JSONResponse:
    return answer(await service.disconnect_connection(caller, connection_id, key))
