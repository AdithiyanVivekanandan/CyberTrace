from collections.abc import Awaitable, Callable
from uuid import UUID

from cybertrace_contracts.names import ConnectionState, Environment
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.errors import AppError
from cybertrace.core.paging import Page, PageRequest
from cybertrace.db import audit
from cybertrace.db.idempotency import Reply, RequestKey, run_once
from cybertrace.domains.auth.service import Caller
from cybertrace.domains.connections import repo
from cybertrace.domains.connections.schemas import Connection, ConnectionDetail, NewConnection


def require_manager(caller: Caller) -> None:
    if caller.me.role not in ("supervisor", "admin"):
        raise AppError("FORBIDDEN", "Only a supervisor or an admin can manage connections.")


async def get_connection(connection: AsyncConnection, connection_id: UUID) -> Connection:
    """The connection, or 404 if this tenant has none with that ID."""
    result = await repo.find(connection, connection_id)
    if result is None:
        raise AppError("NOT_FOUND", "Not found.")
    return result


async def list_connections(caller: Caller, page: PageRequest) -> Page[Connection]:
    async with caller.transaction() as connection:
        return await repo.list_all(connection, page)


async def read_connection(caller: Caller, connection_id: UUID) -> ConnectionDetail:
    """A connection of the caller's tenant with its latest checks."""
    async with caller.transaction() as connection:
        found = await get_connection(connection, connection_id)
        checks = await repo.list_checks(connection, connection_id)
    return ConnectionDetail(**found.model_dump(), checks=checks)


def first_state(new: NewConnection) -> ConnectionState:
    if new.provider == "simulated":
        return "SIMULATED"
    if new.provider in ("upload", "website"):  # Neither has a credential.
        return "CONNECTED"
    return "PENDING_APPROVAL" if new.secret_ref else "MISSING_CREDENTIALS"


async def create_connection(caller: Caller, key: RequestKey, new: NewConnection) -> Reply:
    require_manager(caller)
    environment: Environment = "simulated" if new.provider == "simulated" else "authorized_test"
    async with caller.transaction() as connection:

        async def work() -> Reply:
            created = await repo.create(
                connection, caller.me.tenant_id, new, environment, first_state(new)
            )
            await audit.log(connection, None, "connection.create", "connection", created)
            return Reply.of(201, await get_connection(connection, created))

        return await run_once(connection, caller.me.user_id, "connection.create", key, work)


async def change(
    caller: Caller,
    connection_id: UUID,
    key: RequestKey,
    action: str,
    update: Callable[[AsyncConnection, UUID], Awaitable[None]],
) -> Reply:
    require_manager(caller)
    async with caller.transaction() as connection:

        async def work() -> Reply:
            await get_connection(connection, connection_id)
            await update(connection, connection_id)
            await audit.log(connection, None, action, "connection", connection_id)
            return Reply.of(200, await get_connection(connection, connection_id))

        return await run_once(connection, caller.me.user_id, action, key, work)


async def verify_connection(caller: Caller, connection_id: UUID, key: RequestKey) -> Reply:
    """Ask for a new check. This never claims that a platform works: only a check can."""
    return await change(caller, connection_id, key, "connection.verify", repo.request_check)


async def disconnect_connection(caller: Caller, connection_id: UUID, key: RequestKey) -> Reply:
    return await change(caller, connection_id, key, "connection.disconnect", repo.disconnect)
