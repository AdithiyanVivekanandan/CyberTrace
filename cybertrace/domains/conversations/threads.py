"""What other parts of the backend ask of a thread: its state, and a new reply."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.db import jobs
from cybertrace.domains.conversations import history, repo


async def state_of(connection: AsyncConnection, thread_id: UUID) -> repo.ThreadState | None:
    """None if the caller's case has no such thread."""
    return await repo.thread_state(connection, thread_id)


async def open_thread(connection: AsyncConnection, route_id: UUID) -> None:
    """For a website route. A chat thread is opened by the first message instead."""
    await repo.open_thread(connection, route_id)


async def queue_reply(
    connection: AsyncConnection, case_id: UUID, thread_id: UUID, because: str
) -> None:
    """Ask for a new reply to the newest message. The reply step skips it if one is not needed.

    because makes the job key, so the same reason never queues twice.
    """
    said = history.said(await history.entries(connection, thread_id))
    messages = [entry.event_id for entry in said if entry.direction == "inbound"]
    if messages:
        payload: dict[str, str | None] = {
            "event_id": str(messages[-1]),
            "thread_id": str(thread_id),
        }
        key = f"conversation:{messages[-1]}:{because}"
        await jobs.enqueue(connection, case_id, "conversation", key, payload)


async def answer_again(
    connection: AsyncConnection, case_id: UUID, engagement_id: UUID, epoch: int
) -> None:
    """After a resume: every thread of the engagement gets a fresh look."""
    for thread_id in await repo.threads_of(connection, engagement_id):
        await queue_reply(connection, case_id, thread_id, f"resume:{epoch}")
