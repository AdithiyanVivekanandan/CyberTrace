"""The internal address for uploads and approved pages. Run: make intake

It is a process of its own, apart from the public webhook address, and every request needs the
intake secret. Without a secret set, it takes nothing.
"""

import asyncio
import logging
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import UUID

import uvicorn
from pydantic import SecretStr
from starlette.applications import Starlette
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from cybertrace.capture.documents import Intake, Stored
from cybertrace.capture.fetch import Fetcher
from cybertrace.capture.parsing import Refused
from cybertrace.connectors.base import same
from cybertrace.core.bodies import BodyTooLargeError, read_body
from cybertrace.core.config import DatabaseSettings, IntakeSettings, Settings, SettingsError
from cybertrace.core.intake import MAX_DOCUMENT_BYTES
from cybertrace.core.logging import LogEvent, configure_logging
from cybertrace.db.engines import process_pools

logger = logging.getLogger(__name__)
READ_TIMEOUT_S = 60


class IntakeEvent(LogEvent):
    REFUSED = "intake.refused"
    FAILED = "intake.failed"


Handler = Callable[[Request], Awaitable[Response]]


def secured(secret: SecretStr | None, handler: Handler) -> Handler:
    """Nothing is read from a caller who does not hold the secret."""

    async def check(request: Request) -> Response:
        sent = request.headers.get("authorization", "")
        if secret is None or not same(f"Bearer {secret.get_secret_value()}", sent):
            return JSONResponse({"reason": "NOT_ALLOWED"}, 401)
        try:
            return await handler(request)
        except Refused as refused:
            logger.info(IntakeEvent.REFUSED, extra={"code": refused.reason})
            event_id = None if refused.event_id is None else str(refused.event_id)
            body = {"reason": refused.reason, "retry": refused.retry, "event_id": event_id}
            return JSONResponse(body, 422)

    return check


def identifier(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        raise Refused("BAD_REQUEST") from None


async def upload(request: Request) -> Response:
    intake: Intake = request.app.state.intake
    case_id = identifier(request.query_params.get("case_id", ""))
    try:
        async with asyncio.timeout(READ_TIMEOUT_S):
            data = await read_body(request, MAX_DOCUMENT_BYTES)
    except BodyTooLargeError:
        return JSONResponse({"reason": "TOO_LARGE"}, 413)
    except (TimeoutError, ClientDisconnect):
        return JSONResponse({"reason": "BAD_REQUEST"}, 400)
    return answer(await intake.upload(case_id, data))


async def fetch_source(request: Request) -> Response:
    intake: Intake = request.app.state.intake
    return answer(await intake.fetch_source(identifier(request.path_params["source_id"])))


def answer(stored: Stored) -> Response:
    return JSONResponse(
        {
            "event_id": str(stored.event_id),
            "text_event_id": None if stored.text_event_id is None else str(stored.text_event_id),
            "pages": stored.pages,
        }
    )


async def failed(request: Request, error: Exception) -> Response:
    logger.error(IntakeEvent.FAILED, exc_info=error)
    return JSONResponse({"reason": "UNAVAILABLE", "retry": True}, 503)


def create_app(
    settings: IntakeSettings, databases: DatabaseSettings, fetcher: Fetcher | None = None
) -> Starlette:
    engines = process_pools("capture", databases)

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        app.state.intake = Intake(engines, fetcher or Fetcher())
        yield
        for engine in engines.values():
            await engine.dispose()

    routes = [
        Route("/intake/documents", secured(settings.intake_secret, upload), methods=["POST"]),
        Route(
            "/intake/sources/{source_id}",
            secured(settings.intake_secret, fetch_source),
            methods=["POST"],
        ),
    ]
    return Starlette(routes=routes, lifespan=lifespan, exception_handlers={Exception: failed})


def main() -> None:
    try:
        settings = Settings.load()
        intake = IntakeSettings.load()
        app = create_app(intake, DatabaseSettings.load())
    except SettingsError as error:
        sys.stderr.write(f"{error}\n")
        sys.exit(1)
    configure_logging(settings.log_level)
    uvicorn.run(
        app,
        host=intake.intake_host,
        port=intake.intake_port,
        log_config=None,
        access_log=False,
        server_header=False,
        timeout_graceful_shutdown=30,
    )


if __name__ == "__main__":
    main()
