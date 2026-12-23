"""The SQL of the dispatch endpoints."""

from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.paging import Page, PageRequest
from cybertrace.db.queries import read_one, read_page
from cybertrace.domains.dispatch.schemas import Dispatch, Reconciliation

COLUMNS = "dispatch_id, thread_id, kind, origin, status, content_text, reconcile_note, created_at"
FIND = text(
    f"SELECT {COLUMNS} FROM chat.dispatches"  # noqa: S608 - COLUMNS is a constant
    " WHERE case_id = :case_id AND dispatch_id = :dispatch_id"
)
LIST = text(
    f"SELECT {COLUMNS} FROM chat.dispatches WHERE case_id = :case_id"  # noqa: S608 - a constant
    " ORDER BY created_at DESC, dispatch_id LIMIT :limit OFFSET :offset"
)


async def find(connection: AsyncConnection, case_id: UUID, dispatch_id: UUID) -> Dispatch | None:
    values = {"case_id": case_id, "dispatch_id": dispatch_id}
    return await read_one(connection, FIND, values, Dispatch)


async def list_all(connection: AsyncConnection, case_id: UUID, page: PageRequest) -> Page[Dispatch]:
    return await read_page(connection, LIST, {"case_id": case_id}, page, Dispatch)


async def queue_manual(
    connection: AsyncConnection,
    case_id: UUID,
    thread_id: UUID,
    engagement_id: UUID,
    user_id: UUID,
    content: str,
    epoch: int,
) -> UUID:
    dispatch_id = uuid4()
    await connection.execute(
        text(
            "INSERT INTO chat.dispatches (dispatch_id, action_id, case_id, thread_id,"
            " engagement_id, kind, origin, actor_user_id, content_text, content_sha256, epoch)"
            " SELECT :dispatch_id, :action_id, :case_id, :thread_id, :engagement_id,"
            " CASE c.provider WHEN 'website' THEN 'web_form' ELSE 'chat_message' END,"
            " 'investigator', :user_id, CAST(:content AS text),"
            " sha256(convert_to(CAST(:content AS text), 'UTF8')), :epoch FROM chat.threads t"
            " JOIN channel.connections c ON c.connection_id = t.connection_id"
            " WHERE t.thread_id = :thread_id"
        ),
        {
            "dispatch_id": dispatch_id,
            "action_id": uuid4(),
            "case_id": case_id,
            "thread_id": thread_id,
            "engagement_id": engagement_id,
            "user_id": user_id,
            "content": content,
            "epoch": epoch,
        },
    )
    return dispatch_id


async def reconcile(
    connection: AsyncConnection,
    dispatch_id: UUID,
    user_id: UUID,
    found: Reconciliation,
) -> bool:
    """False unless the dispatch is UNKNOWN."""
    result = await connection.execute(
        text(
            "UPDATE chat.dispatches SET status = :status, reconciled_by = :user_id,"
            " reconcile_note = :note WHERE dispatch_id = :dispatch_id AND status = 'UNKNOWN'"
            " RETURNING dispatch_id"
        ),
        {
            "dispatch_id": dispatch_id,
            "status": found.outcome.upper(),
            "user_id": user_id,
            "note": found.note,
        },
    )
    return result.first() is not None
