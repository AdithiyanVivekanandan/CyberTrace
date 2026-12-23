from uuid import UUID, uuid4

from cybertrace_contracts.names import ConnectionState, Environment
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.paging import Page, PageRequest
from cybertrace.db.queries import read_one, read_page
from cybertrace.domains.connections.schemas import Check, Connection, NewConnection

# secret_ref and last_error are left out on purpose: neither may reach the dashboard.
LIST = text(
    "SELECT connection_id, provider, label, account_ref, environment, receive_mode, auth_state,"
    " verified_live_at, last_inbound_at, last_outbound_at,"
    " (SELECT coalesce(json_agg(json_build_object('operation', operation, 'state', state)"
    "    ORDER BY operation), '[]') FROM channel.capabilities p"
    "   WHERE p.connection_id = c.connection_id) AS capabilities"
    " FROM channel.connections c ORDER BY label, connection_id LIMIT :limit OFFSET :offset"
)
FIND = text(
    "SELECT connection_id, provider, label, account_ref, environment, receive_mode, auth_state,"
    " verified_live_at, last_inbound_at, last_outbound_at,"
    " (SELECT coalesce(json_agg(json_build_object('operation', operation, 'state', state)"
    "    ORDER BY operation), '[]') FROM channel.capabilities p"
    "   WHERE p.connection_id = c.connection_id) AS capabilities"
    " FROM channel.connections c WHERE connection_id = :connection_id"
)


CHECKS = text(
    "SELECT kind, result, detail, run_at FROM channel.verification_runs"
    " WHERE connection_id = :connection_id ORDER BY run_at DESC, run_id LIMIT 20"
)


async def list_checks(connection: AsyncConnection, connection_id: UUID) -> list[Check]:
    rows = await connection.execute(CHECKS, {"connection_id": connection_id})
    return [Check.model_validate(dict(row)) for row in rows.mappings()]


async def list_all(connection: AsyncConnection, page: PageRequest) -> Page[Connection]:
    return await read_page(connection, LIST, {}, page, Connection)


async def find(connection: AsyncConnection, connection_id: UUID) -> Connection | None:
    return await read_one(connection, FIND, {"connection_id": connection_id}, Connection)


async def create(
    connection: AsyncConnection,
    tenant_id: UUID,
    new: NewConnection,
    environment: Environment,
    state: ConnectionState,
) -> UUID:
    connection_id = uuid4()
    values = {
        "connection_id": connection_id,
        "tenant_id": tenant_id,
        "environment": environment,
        "state": state,
    }
    await connection.execute(
        text(
            "INSERT INTO channel.connections (connection_id, tenant_id, provider, label,"
            " account_ref, secret_ref, environment, receive_mode, auth_state)"
            " VALUES (:connection_id, :tenant_id, :provider, :label, :account_ref, :secret_ref,"
            " :environment, :receive_mode, :state)"
        ),
        values | new.model_dump(),
    )
    return connection_id


async def request_check(connection: AsyncConnection, connection_id: UUID) -> None:
    """Set the state that is true before anyone has asked the platform."""
    await connection.execute(
        text(
            "UPDATE channel.connections SET last_error = NULL, auth_state = CASE"
            " WHEN provider = 'simulated' THEN 'SIMULATED'"
            " WHEN provider IN ('upload', 'website') THEN 'CONNECTED'"
            " WHEN secret_ref IS NULL THEN 'MISSING_CREDENTIALS' ELSE 'PENDING_APPROVAL' END"
            " WHERE connection_id = :connection_id"
        ),
        {"connection_id": connection_id},
    )


async def disconnect(connection: AsyncConnection, connection_id: UUID) -> None:
    await connection.execute(
        text(
            "UPDATE channel.connections SET auth_state = 'DISCONNECTED'"
            " WHERE connection_id = :connection_id"
        ),
        {"connection_id": connection_id},
    )
