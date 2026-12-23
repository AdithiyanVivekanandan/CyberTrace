from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.paging import Page, PageRequest
from cybertrace.db.queries import read_page
from cybertrace.domains.sources.schemas import NewSource, Source

COLUMNS = "source_id, url, source_ref, scope, requested_by, requested_at, approved_at, revoked_at"
LIST = text(
    f"SELECT {COLUMNS} FROM control.approved_sources WHERE case_id = :case_id"  # noqa: S608
    " ORDER BY requested_at DESC, source_id LIMIT :limit OFFSET :offset"
)
FIND = text(
    f"SELECT {COLUMNS} FROM control.approved_sources"  # noqa: S608
    " WHERE case_id = :case_id AND source_id = :source_id"
)


async def list_sources(
    connection: AsyncConnection, case_id: UUID, page: PageRequest
) -> Page[Source]:
    return await read_page(connection, LIST, {"case_id": case_id}, page, Source)


async def find(connection: AsyncConnection, case_id: UUID, source_id: UUID) -> Source | None:
    result = await connection.execute(FIND, {"case_id": case_id, "source_id": source_id})
    row = result.mappings().first()
    return Source.model_validate(dict(row)) if row else None


async def insert(
    connection: AsyncConnection, case_id: UUID, source_id: UUID, user_id: UUID, new: NewSource
) -> None:
    await connection.execute(
        text(
            "INSERT INTO control.approved_sources"
            " (source_id, case_id, url, scope, requested_by)"
            " VALUES (:source_id, :case_id, :url, :scope, :user_id)"
        ),
        {
            "source_id": source_id,
            "case_id": case_id,
            "url": new.url,
            "scope": new.scope,
            "user_id": user_id,
        },
    )


async def approve(connection: AsyncConnection, source_id: UUID) -> None:
    await connection.execute(
        text("SELECT control.approve_source(:source_id)"), {"source_id": source_id}
    )


async def revoke(connection: AsyncConnection, source_id: UUID) -> None:
    await connection.execute(
        text("SELECT control.revoke_source(:source_id)"), {"source_id": source_id}
    )
