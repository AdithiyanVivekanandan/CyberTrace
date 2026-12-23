"""The public address for platforms. Run: make capture"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from starlette.applications import Starlette
from starlette.requests import ClientDisconnect, Request
from starlette.responses import Response
from starlette.routing import Route

from cybertrace.capture.service import Capture
from cybertrace.connectors.registry import Connectors
from cybertrace.core.bodies import BodyTooLargeError, read_body
from cybertrace.core.config import CaptureSettings, DatabaseSettings
from cybertrace.core.http import create_http_client
from cybertrace.core.logging import LogEvent
from cybertrace.db.engines import process_pools

logger = logging.getLogger(__name__)
MAX_BODY_BYTES = 3_000_000  # The largest delivery that WhatsApp documents.
READ_TIMEOUT_S = 10


class CaptureEvent(LogEvent):
    DELIVERY = "capture.delivery"
    FAILED = "capture.failed"


async def receive(request: Request) -> Response:
    capture: Capture = request.app.state.capture
    reference = request.path_params["connection_id"]
    started = time.monotonic()
    try:
        async with asyncio.timeout(READ_TIMEOUT_S):
            body = await read_body(request, MAX_BODY_BYTES)
    except BodyTooLargeError as error:
        source = await capture.find_webhook_connection(reference)
        await capture.reject(source, "too_large", error.received, truncated=True)
        return Response(status_code=413)
    except TimeoutError:
        return Response(status_code=408)
    except ClientDisconnect:
        return Response(status_code=400)
    status = await capture.receive_webhook(reference, request.headers, body)
    duration = round((time.monotonic() - started) * 1000)
    logger.info(CaptureEvent.DELIVERY, extra={"status_code": status, "duration_ms": duration})
    return Response(status_code=status)


async def challenge(request: Request) -> Response:
    """A platform asks whether this address is ours. It is answered only with the right secret."""
    capture: Capture = request.app.state.capture
    reference = request.path_params["connection_id"]
    answer = await capture.answer_challenge(reference, request.query_params)
    if answer is None:
        return Response(status_code=403)
    return Response(answer.body, media_type=answer.media_type)


async def failed(request: Request, error: Exception) -> Response:
    """Nothing was committed, so the platform must send it again."""
    logger.error(CaptureEvent.FAILED, exc_info=error)
    return Response(status_code=503)


def create_app(settings: CaptureSettings, databases: DatabaseSettings) -> Starlette:
    engines = process_pools("capture", databases)

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        async with create_http_client() as http:
            app.state.capture = Capture(engines, Connectors.configured(http, settings))
            yield
        for engine in engines.values():
            await engine.dispose()

    routes = [
        Route("/hooks/{connection_id}", receive, methods=["POST"]),
        Route("/hooks/{connection_id}", challenge, methods=["GET"]),
    ]
    return Starlette(routes=routes, lifespan=lifespan, exception_handlers={Exception: failed})
