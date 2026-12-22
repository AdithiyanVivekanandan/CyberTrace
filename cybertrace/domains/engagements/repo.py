from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.paging import Page, PageRequest
from cybertrace.db.queries import read_one, read_page
from cybertrace.domains.engagements.schemas import (
    Engagement,
    EngagementCommand,
    EngagementStatus,
    NewEngagement,
    Route,
)

LIST = text(
    "SELECT engagement_id, participant_id, connection_id, objective, test_persona,"
    " collect_allowed, reply_allowed, allowed_actions, max_sends_per_hour, mode, epoch,"
    " expires_at, approved_by, approved_at FROM control.engagements WHERE case_id = :case_id"
    " ORDER BY expires_at DESC, engagement_id LIMIT :limit OFFSET :offset"
)
FIND = text(
    "SELECT engagement_id, participant_id, connection_id, objective, test_persona,"
    " collect_allowed, reply_allowed, allowed_actions, max_sends_per_hour, mode, epoch,"
    " expires_at, approved_by, approved_at FROM control.engagements"
    " WHERE case_id = :case_id AND engagement_id = :engagement_id"
)
RUN_COMMAND = text(
    "SELECT CAST(:engagement_id AS uuid) AS engagement_id, mode, epoch"
    " FROM control.engagement_command(:engagement_id, :command, :expected_epoch, :key,"
    " :request_sha256, :reason)"
)


async def list_all(
    connection: AsyncConnection, case_id: UUID, page: PageRequest
) -> Page[Engagement]:
    return await read_page(connection, LIST, {"case_id": case_id}, page, Engagement)


async def find(
    connection: AsyncConnection, case_id: UUID, engagement_id: UUID
) -> Engagement | None:
    values = {"case_id": case_id, "engagement_id": engagement_id}
    return await read_one(connection, FIND, values, Engagement)


async def create(
    connection: AsyncConnection, tenant_id: UUID, case_id: UUID, user_id: UUID, new: NewEngagement
) -> UUID:
    engagement_id = uuid4()
    await connection.execute(
        text(
            "INSERT INTO control.engagements (engagement_id, tenant_id, case_id, participant_id,"
            " connection_id, objective, test_persona, collect_allowed, reply_allowed,"
            " allowed_actions, max_sends_per_hour, expires_at, created_by)"
            " VALUES (:engagement_id, :tenant_id, :case_id, :participant_id, :connection_id,"
            " :objective, :test_persona, :collect_allowed, :reply_allowed, :allowed_actions,"
            " :max_sends_per_hour, :expires_at, :user_id)"
        ),
        {
            "engagement_id": engagement_id,
            "tenant_id": tenant_id,
            "case_id": case_id,
            "user_id": user_id,
            **new.model_dump(),
        },
    )
    return engagement_id


async def lock(connection: AsyncConnection, engagement_id: UUID) -> None:
    """Take the lock that every command on this engagement takes."""
    await connection.execute(
        text("SELECT control.engagement_lock(:engagement_id)"), {"engagement_id": engagement_id}
    )


async def run_command(
    connection: AsyncConnection,
    engagement_id: UUID,
    command: EngagementCommand,
    key: str,
    request_sha256: bytes,
) -> EngagementStatus:
    values = {"engagement_id": engagement_id, "key": key, "request_sha256": request_sha256}
    result = await connection.execute(RUN_COMMAND, values | command.model_dump())
    return EngagementStatus.model_validate(dict(result.mappings().one()))


async def create_route(
    connection: AsyncConnection,
    case_id: UUID,
    engagement: Engagement,
    user_id: UUID,
    provider_thread_ref: str,
) -> Route:
    result = await connection.execute(
        text(
            "INSERT INTO control.thread_routes (route_id, case_id, engagement_id, connection_id,"
            " provider_thread_ref, created_by)"
            " VALUES (:route_id, :case_id, :engagement_id, :connection_id, :thread, :user_id)"
            " RETURNING route_id, engagement_id, connection_id, provider_thread_ref, status"
        ),
        {
            "route_id": uuid4(),
            "case_id": case_id,
            "engagement_id": engagement.engagement_id,
            "connection_id": engagement.connection_id,
            "thread": provider_thread_ref,
            "user_id": user_id,
        },
    )
    return Route.model_validate(dict(result.mappings().one()))
