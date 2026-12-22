"""Turns every exception into the one error shape."""

import logging
from uuid import UUID

from cybertrace_contracts.api import ErrorDetail, ErrorResponse
from cybertrace_contracts.names import ErrorCode
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import JsonValue
from sqlalchemy.exc import DataError, DBAPIError, OperationalError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException

from cybertrace.core.errors import AppError
from cybertrace.core.logging import LogEvent

logger = logging.getLogger(__name__)
READING = frozenset({"GET", "HEAD", "OPTIONS"})
MAX_FIELDS = 20

STATUS: dict[ErrorCode, int] = {
    "BAD_REQUEST": 400,
    "IDEMPOTENCY_KEY_REQUIRED": 400,
    "NOT_AUTHENTICATED": 401,
    "LOGIN_FAILED": 401,
    "FORBIDDEN": 403,
    "NOT_A_MEMBER": 403,
    "ORIGIN_REFUSED": 403,
    "NOT_FOUND": 404,
    "METHOD_NOT_ALLOWED": 405,
    "CONFLICT": 409,
    "EPOCH_CONFLICT": 409,
    "STALE_PROPOSAL": 409,
    "LEASE_LOST": 409,
    "IDEMPOTENCY_MISMATCH": 409,
    "BODY_TOO_LARGE": 413,
    "VALIDATION_FAILED": 422,
    "INVALID_TRANSITION": 422,
    "COVERAGE_INCOMPLETE": 422,
    "INVALID_SOURCE_SPAN": 422,
    "TOO_MANY_ATTEMPTS": 429,
    "INTERNAL_ERROR": 500,
    "UNAVAILABLE": 503,
}
Answer = tuple[ErrorCode, str]
NOT_FOUND: Answer = ("NOT_FOUND", "Not found.")
FORBIDDEN: Answer = ("FORBIDDEN", "You are not allowed to do this.")
ORIGIN_REFUSED: Answer = (
    "ORIGIN_REFUSED",
    "Requests like this from another site are not accepted.",
)
INVALID: Answer = ("VALIDATION_FAILED", "Some values are invalid.")
BY_SQLSTATE: dict[str, Answer] = {
    "CT403": FORBIDDEN,
    "CT409": ("CONFLICT", "This changed in the meantime. Reload and try again."),
    "CT410": ("IDEMPOTENCY_MISMATCH", "This key was used for a different request."),
    "CT422": ("INVALID_TRANSITION", "This is not possible in the current state."),
    "42501": FORBIDDEN,
    "23505": ("CONFLICT", "This already exists."),
    "23503": INVALID,
    "23514": INVALID,
}
INTERNAL: Answer = ("INTERNAL_ERROR", "Something went wrong.")
BAD_REQUEST: Answer = ("BAD_REQUEST", "The request could not be read.")
BY_HTTP_STATUS: dict[int, Answer] = {
    404: NOT_FOUND,
    405: ("METHOD_NOT_ALLOWED", "This address does not support that method."),
    413: ("BODY_TOO_LARGE", "The request is too large."),
}


class ErrorEvent(LogEvent):
    REQUEST_FAILED = "api.request_failed"


def database_error(error: SQLAlchemyError, method: str) -> AppError:
    state = getattr(error.orig, "sqlstate", None) if isinstance(error, DBAPIError) else None
    if state == "42501" and method in READING:
        return AppError(*NOT_FOUND)
    if state in BY_SQLSTATE:
        return AppError(*BY_SQLSTATE[state])
    if isinstance(error, DataError):
        return AppError(*INVALID)
    if isinstance(error, OperationalError | PoolTimeoutError):
        return AppError("UNAVAILABLE", "The service is busy. Try again soon.")
    return AppError(*INTERNAL)


def validation_error(error: RequestValidationError) -> AppError:
    fields: list[JsonValue] = [
        {"field": ".".join(map(str, item["loc"]))[:200], "problem": str(item["msg"])[:200]}
        for item in error.errors()[:MAX_FIELDS]
    ]
    return AppError(*INVALID, {"fields": fields})


def app_error(error: Exception, method: str) -> AppError:
    match error:
        case AppError():
            return error
        case SQLAlchemyError():
            return database_error(error, method)
        case RequestValidationError():
            return validation_error(error)
        case UnicodeEncodeError():  # JSON can hold half a character, which UTF-8 cannot.
            return AppError(*INVALID)
        case HTTPException():
            return AppError(*BY_HTTP_STATUS.get(error.status_code, BAD_REQUEST))
    return AppError(*INTERNAL)


def error_body(shown: AppError) -> JSONResponse:
    detail = ErrorDetail(code=shown.code, message=shown.message, details=shown.details)
    return JSONResponse(ErrorResponse(error=detail).model_dump(mode="json"), STATUS[shown.code])


async def error_response(request: Request, error: Exception) -> JSONResponse:
    shown = app_error(error, request.method)
    if STATUS[shown.code] >= 500:
        request_id: UUID = request.state.request_id
        logger.error(ErrorEvent.REQUEST_FAILED, exc_info=error, extra={"request_id": request_id})
    return error_body(shown)
