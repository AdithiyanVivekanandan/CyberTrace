from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from cybertrace.api import health
from cybertrace.api.errors import error_response
from cybertrace.api.middleware import RequestMiddleware
from cybertrace.core.config import ApiSettings, DatabaseSettings
from cybertrace.core.errors import AppError
from cybertrace.db.engines import process_pools
from cybertrace.domains.auth.router import router as auth_router


def create_app(settings: ApiSettings, databases: DatabaseSettings) -> FastAPI:
    pools = process_pools("api", databases)

    @asynccontextmanager
    async def close_pools_at_the_end(_: FastAPI) -> AsyncIterator[None]:
        yield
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
    for kind in (AppError, SQLAlchemyError, RequestValidationError, HTTPException):
        app.add_exception_handler(kind, error_response)
    app.add_middleware(RequestMiddleware, allowed_origins=settings.allowed_origins)
    app.add_middleware(  # Added last, so it is outermost and also covers error responses.
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Idempotency-Key"],
        expose_headers=["X-Request-ID"],
    )
    app.include_router(health.router)
    app.include_router(auth_router, prefix="/v1")
    return app
