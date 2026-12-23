from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, JsonValue
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


class Row(BaseModel):
    seq: int
    event_type: str
    payload: dict[str, JsonValue]
    at: datetime


async def peek_user(connection: AsyncConnection, token_sha256: bytes) -> UUID | None:
    """The user of a live session. Looking does not keep the session alive."""
    result = await connection.execute(
        text("SELECT user_id FROM control.peek_session(:token)"), {"token": token_sha256}
    )
    found: UUID | None = result.scalar_one_or_none()
    return found


async def last_seq(connection: AsyncConnection, case_id: UUID) -> int:
    result = await connection.execute(
        text("SELECT coalesce(max(seq), 0) FROM audit.ui_events WHERE case_id = :case_id"),
        {"case_id": case_id},
    )
    return int(result.scalar_one())


async def after(connection: AsyncConnection, case_id: UUID, seq: int, limit: int) -> list[Row]:
    result = await connection.execute(
        text(
            "SELECT seq, event_type, payload, at FROM audit.ui_events"
            " WHERE case_id = :case_id AND seq > :seq ORDER BY seq LIMIT :limit"
        ),
        {"case_id": case_id, "seq": seq, "limit": limit},
    )
    return [Row.model_validate(dict(row)) for row in result.mappings()]
