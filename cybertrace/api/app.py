from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from cybertrace_contracts.api import ErrorResponse
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from cybertrace.api import health
from cybertrace.api.errors import error_response
from cybertrace.api.middleware import CorsMiddleware, GuardMiddleware, RequestMiddleware
from cybertrace.core.config import ApiSettings, DatabaseSettings
from cybertrace.core.errors import AppError
from cybertrace.core.http import create_http_client
from cybertrace.core.intake import IntakeClient
from cybertrace.db.engines import process_pools
from cybertrace.domains.auth.router import router as auth_router
from cybertrace.domains.cases.router import router as cases_router
from cybertrace.domains.connections.router import router as connections_router
from cybertrace.domains.conversations.router import router as conversations_router
from cybertrace.domains.dispatch.router import router as dispatch_router
from cybertrace.domains.engagements.router import router as engagements_router
from cybertrace.domains.evidence.router import router as evidence_router
from cybertrace.domains.intelligence.router import router as intelligence_router
from cybertrace.domains.oversight.router import router as oversight_router
from cybertrace.domains.reports.router import router as reports_router
from cybertrace.domains.sources.router import router as sources_router
from cybertrace.domains.stream.router import router as stream_router
from cybertrace.domains.stream.service import Slots
from cybertrace.domains.uploads.router import router as uploads_router


def create_app(settings: ApiSettings, databases: DatabaseSettings) -> FastAPI:
    pools = process_pools("api", databases)
    http = create_http_client()

    @asynccontextmanager
    async def close_pools_at_the_end(_: FastAPI) -> AsyncIterator[None]:
        yield
        await http.aclose()
        for pool in pools.values():
            await pool.dispose()

    app = FastAPI(
        title="CyberTrace API",
        version="1",
        docs_url=None,
        redoc_url=None,
        lifespan=close_pools_at_the_end,
    )
    app.state.pools = pools
    app.state.streams = Slots()
    app.state.intake = IntakeClient.configured(http, settings)
    for kind in (AppError, SQLAlchemyError, RequestValidationError, HTTPException):
        app.add_exception_handler(kind, error_response)
    # The last one added is the outermost.
    app.add_middleware(GuardMiddleware, allowed_origins=settings.allowed_origins)
    app.add_middleware(
        CorsMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Idempotency-Key", "Last-Event-ID"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestMiddleware)
    app.include_router(health.router)
    errors: dict[int | str, dict[str, object]] = {
        422: {"model": ErrorResponse, "description": "Invalid values"},
        "default": {"model": ErrorResponse, "description": "Every other error"},
    }
    routers = (
        auth_router,
        cases_router,
        engagements_router,
        connections_router,
        dispatch_router,
        conversations_router,
        evidence_router,
        intelligence_router,
        oversight_router,
        uploads_router,
        sources_router,
        reports_router,
        stream_router,
    )
    for router in routers:
        app.include_router(router, prefix="/v1", responses=errors)
    return app
