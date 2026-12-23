import hashlib
from typing import Annotated

from fastapi import Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncEngine

from cybertrace.core.errors import AppError
from cybertrace.core.intake import IntakeClient
from cybertrace.core.paging import PageRequest
from cybertrace.db.idempotency import Reply, RequestKey
from cybertrace.db.logins import Database
from cybertrace.domains.auth import service
from cybertrace.domains.auth.service import Caller

# With this prefix a browser accepts the cookie only if it is Secure and set by this exact host.
SESSION_COOKIE = "__Host-session"


def case_engine(request: Request) -> AsyncEngine:
    engine: AsyncEngine = request.app.state.pools[Database.CASE]
    return engine


CaseEngine = Annotated[AsyncEngine, Depends(case_engine)]


def evidence_engine(request: Request) -> AsyncEngine:
    """Its login may only call the two case-checked read functions and name a receipt."""
    engine: AsyncEngine = request.app.state.pools[Database.EVIDENCE]
    return engine


EvidenceEngine = Annotated[AsyncEngine, Depends(evidence_engine)]


def intake_client(request: Request) -> IntakeClient | None:
    """Nothing if no intake secret is set."""
    client: IntakeClient | None = request.app.state.intake
    return client


Intake = Annotated[IntakeClient | None, Depends(intake_client)]


def session_token(request: Request) -> str | None:
    return request.cookies.get(SESSION_COOKIE)


SessionToken = Annotated[str | None, Depends(session_token)]


async def current_caller(engine: CaseEngine, token: SessionToken) -> Caller:
    return await service.find_caller(engine, token)


CurrentCaller = Annotated[Caller, Depends(current_caller)]


async def request_key(
    request: Request, idempotency_key: Annotated[str | None, Header()] = None
) -> RequestKey:
    """The key of this request, with a digest of everything that must match on a repeat."""
    if not idempotency_key or len(idempotency_key) > 200:
        raise AppError(
            "IDEMPOTENCY_KEY_REQUIRED", "Send an Idempotency-Key header of 1 to 200 characters."
        )
    target = f"{request.method} {request.url.path}?{request.url.query}\n".encode()
    return RequestKey(idempotency_key, hashlib.sha256(target + await request.body()).digest())


IdempotencyKey = Annotated[RequestKey, Depends(request_key)]
PageQuery = Annotated[PageRequest, Query()]


def answer(reply: Reply) -> JSONResponse:
    return JSONResponse(reply.body, reply.status)
