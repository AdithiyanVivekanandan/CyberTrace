from collections.abc import AsyncIterator
from typing import Annotated, override
from uuid import UUID

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from cybertrace.api.dependencies import CaseEngine, SessionToken
from cybertrace.domains.auth.service import digest
from cybertrace.domains.stream import service

router = APIRouter(prefix="/cases/{case_id}", tags=["stream"])


class EventStream(StreamingResponse):
    """Holds one of the user's places for as long as it is being sent."""

    media_type = "text/event-stream"

    def __init__(self, body: AsyncIterator[str], slots: service.Slots, user: UUID) -> None:
        super().__init__(body)
        self.slots = slots
        self.user = user

    @override
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        with self.slots.hold(self.user):
            await super().__call__(scope, receive, send)


@router.get("/stream", response_class=StreamingResponse)
async def stream(
    request: Request,
    token: SessionToken,
    engine: CaseEngine,
    case_id: UUID,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    """One event per change: IDs and states only. Read the rest over REST."""
    session = digest(token or "")  # No session has the digest of nothing.
    user_id = await service.watcher(engine, session)
    seq = await service.start_after(engine, user_id, case_id, last_event_id)
    body = service.updates(engine, session, case_id, seq)
    return EventStream(body, request.app.state.streams, user_id)
