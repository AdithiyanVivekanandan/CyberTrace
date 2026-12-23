import logging
import re
import time
from typing import override
from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from cybertrace.api.errors import ORIGIN_REFUSED, READING, error_body, error_response
from cybertrace.core.errors import AppError
from cybertrace.core.intake import MAX_DOCUMENT_BYTES
from cybertrace.core.logging import LogEvent

logger = logging.getLogger(__name__)
MAX_BODY_BYTES = 1_000_000
UPLOAD_PATH = re.compile(r"/v1/cases/[^/]+/uploads")  # The one place that takes a whole file.
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=31536000",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


class RequestEvent(LogEvent):
    HANDLED = "api.request"


class RequestMiddleware:
    """Gives every answer an ID, security headers and a log line. It is the outermost layer."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid4()
        Request(scope).state.request_id = request_id
        started = time.monotonic()
        status: int | None = None

        async def send_with_headers(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers.update(SECURITY_HEADERS | {"X-Request-ID": str(request_id)})
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            duration = round((time.monotonic() - started) * 1000)
            fields = {"request_id": request_id, "status_code": status, "duration_ms": duration}
            logger.info(RequestEvent.HANDLED, extra=fields)


class CorsMiddleware(CORSMiddleware):
    """The standard rules, but a refused preflight has the one error shape."""

    @override
    def preflight_response(self, request_headers: Headers) -> Response:
        response = super().preflight_response(request_headers)
        return response if response.status_code == 200 else error_body(AppError(*ORIGIN_REFUSED))


class GuardMiddleware:
    """Checks the origin, limits the body and turns every exception into a safe error.

    It is inside CORS, so the dashboard can read these errors too.
    """

    def __init__(self, app: ASGIApp, allowed_origins: list[str]) -> None:
        self.app = app
        self.allowed_origins = allowed_origins

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        upload = request.method == "POST" and UPLOAD_PATH.fullmatch(request.url.path)
        limit = MAX_DOCUMENT_BYTES if upload else MAX_BODY_BYTES
        answering = False
        received = 0

        async def receive_with_limit() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(413)  # FastAPI passes on this type only.
            return message

        async def send_and_note(message: Message) -> None:
            nonlocal answering
            answering = True
            await send(message)

        try:
            self.check_origin(request)
            await self.app(scope, receive_with_limit, send_and_note)
        except Exception as error:
            if answering:
                raise  # Part of the answer is already sent. The server closes the connection.
            response = await error_response(request, error)
            await response(scope, receive, send)

    def check_origin(self, request: Request) -> None:
        """Browsers send Origin with every changing request, and a page cannot fake it."""
        if (
            request.method not in READING
            and request.headers.get("origin") not in self.allowed_origins
        ):
            raise AppError(*ORIGIN_REFUSED)
