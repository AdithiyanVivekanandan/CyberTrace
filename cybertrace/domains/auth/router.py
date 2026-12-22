from fastapi import APIRouter, Request, Response

from cybertrace.api.dependencies import SESSION_COOKIE, CaseEngine, CurrentCaller, SessionToken
from cybertrace.domains.auth import service
from cybertrace.domains.auth.schemas import LoginRequest, Me

router = APIRouter(tags=["auth"])


@router.post("/auth/login", status_code=204)
async def log_in(
    login: LoginRequest,
    request: Request,
    response: Response,
    engine: CaseEngine,
    old_token: SessionToken,
) -> None:
    host = request.client.host if request.client else ""
    token = await service.log_in(engine, login, host, old_token)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(service.SESSION_LIFETIME.total_seconds()),
        secure=True,
        httponly=True,
        samesite="strict",
    )


@router.post("/auth/logout", status_code=204)
async def log_out(response: Response, engine: CaseEngine, token: SessionToken) -> None:
    await service.log_out(engine, token)
    response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True, samesite="strict")


@router.get("/me")
async def me(caller: CurrentCaller) -> Me:
    return caller.me
