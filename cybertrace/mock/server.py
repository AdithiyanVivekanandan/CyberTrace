import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import get_args

from cybertrace_contracts.names import ErrorCode
from cybertrace_contracts.registry import load_fixtures
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.exceptions import HTTPException

from cybertrace.api.dependencies import SESSION_COOKIE
from cybertrace.api.errors import STATUS, app_error, error_body
from cybertrace.api.middleware import CorsMiddleware
from cybertrace.core.errors import AppError
from cybertrace.mock.examples import BUILT, LATER, Example

STREAM_PATH = "/v1/cases/{case_id}/stream"
FILES = ["/v1/cases/{case_id}/receipts/{receipt_id}/raw", "/v1/cases/{case_id}/exports/{export_id}"]
CODES: dict[str, ErrorCode] = {code: code for code in get_args(ErrorCode)}


def requested_error(request: Request) -> Response | None:
    """?mock=EPOCH_CONFLICT makes any endpoint answer with that error."""
    wanted = request.query_params.get("mock")
    if wanted is None or wanted == "EMPTY":
        return None
    code = CODES.get(wanted, "BAD_REQUEST")
    return error_body(AppError(code, f"Mock error with status {STATUS[code]}."))


def handler(example: Example) -> Callable[[Request], Awaitable[Response]]:
    async def answer(request: Request) -> Response:
        if error := requested_error(request):
            return error
        if example.status == 204:
            response = Response(status_code=204)
            if example.path.endswith("/login"):
                response.set_cookie(
                    SESSION_COOKIE, "mock", secure=True, httponly=True, samesite="strict"
                )
            return response
        body = example.body
        if request.query_params.get("mock") == "EMPTY" and isinstance(body, dict | list):
            body = [] if isinstance(body, list) else {**body, "items": []}
        return JSONResponse(body, example.status)

    return answer


async def stream(request: Request) -> Response:
    """Send every live update once. Last-Event-ID continues after that number."""
    if error := requested_error(request):
        return error
    last = request.headers.get("last-event-id", "0")
    after = int(last) if last.isascii() and last.isdigit() and len(last) < 10 else 0
    updates = [example["data"] for example in load_fixtures("live_update")["valid"]]

    async def events() -> AsyncIterator[str]:
        for update in updates:
            if isinstance(update, dict) and int(str(update["seq"])) > after:
                yield f"id: {update['seq']}\ndata: {json.dumps(update)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


async def file(request: Request) -> Response:
    return requested_error(request) or Response(
        b"simulated file", media_type="application/octet-stream"
    )


async def index() -> dict[str, list[str]]:
    """Every endpoint. The shapes under later may still change."""
    return {
        "built": [f"{item.method} {item.path}" for item in BUILT],
        "later": [f"{item.method} {item.path}" for item in LATER]
        + [f"GET {path}" for path in [STREAM_PATH, *FILES]],
        "errors": sorted(CODES),
    }


async def refused(request: Request, error: Exception) -> Response:
    return error_body(app_error(error, request.method))


def create_mock(allowed_origins: list[str]) -> FastAPI:
    app = FastAPI(title="CyberTrace mock API", openapi_url=None, docs_url=None, redoc_url=None)
    app.add_api_route("/", index, methods=["GET"])
    for example in [*BUILT, *LATER]:
        app.add_api_route(
            example.path, handler(example), methods=[example.method], response_model=None
        )
    app.add_api_route(STREAM_PATH, stream, methods=["GET"], response_model=None)
    for path in FILES:
        app.add_api_route(path, file, methods=["GET"], response_model=None)
    app.add_exception_handler(HTTPException, refused)
    app.add_middleware(
        CorsMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Idempotency-Key", "Last-Event-ID"],
        expose_headers=["X-Request-ID"],
    )
    return app
