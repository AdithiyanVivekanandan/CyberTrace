import logging
import time
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from cybertrace.api.errors import READING, error_response
from cybertrace.core.errors import AppError
from cybertrace.core.logging import LogEvent

logger = logging.getLogger(__name__)
MAX_BODY_BYTES = 1_000_000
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
    """Gives every request an ID, a log line, security headers, limits and a safe error."""

    def __init__(self, app: ASGIApp, allowed_origins: list[str]) -> None:
        self.app = app
        self.allowed_origins = allowed_origins

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)
        request.state.request_id = request_id = uuid4()
        started = time.monotonic()
        status: int | None = None
        received = 0

        async def receive_with_limit() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > MAX_BODY_BYTES:
                raise HTTPException(413)  # FastAPI passes on this type only.
            return message

        async def send_with_headers(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers.update(SECURITY_HEADERS | {"X-Request-ID": str(request_id)})
            await send(message)

        try:
            self.check_origin(request)
            await self.app(scope, receive_with_limit, send_with_headers)
        except Exception as error:
            if status is not None:
                raise  # Part of the answer is already sent. The server closes the connection.
            response = await error_response(request, error)
            await response(scope, receive, send_with_headers)
        finally:
            duration = round((time.monotonic() - started) * 1000)
            fields = {"request_id": request_id, "status_code": status, "duration_ms": duration}
            logger.info(RequestEvent.HANDLED, extra=fields)

    def check_origin(self, request: Request) -> None:
        """Browsers send Origin with every changing request, and a page cannot fake it."""
        if (
            request.method not in READING
            and request.headers.get("origin") not in self.allowed_origins
        ):
            raise AppError("ORIGIN_REFUSED", "Requests from this address are not accepted.")
