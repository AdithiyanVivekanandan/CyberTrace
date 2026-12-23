"""Uploads: check the case, hand the bytes to intake, and record who sent them.

No case_db transaction is open while the file travels.
"""

import hashlib
from collections.abc import AsyncIterable, AsyncIterator
from uuid import UUID

from cybertrace_contracts.names import ErrorCode
from pydantic import JsonValue

from cybertrace.core.errors import AppError
from cybertrace.core.intake import IntakeClient, IntakeError
from cybertrace.db import audit
from cybertrace.domains.auth.service import Caller
from cybertrace.domains.cases import service as cases
from cybertrace.domains.uploads.schemas import Document

REFUSALS: dict[str, tuple[ErrorCode, str]] = {
    "NOT_A_PDF": ("VALIDATION_FAILED", "Only PDF files are accepted."),
    "ENCRYPTED": ("VALIDATION_FAILED", "The PDF is encrypted. Upload it without a password."),
    "BROKEN": ("VALIDATION_FAILED", "The PDF is damaged and cannot be read."),
    "UNREADABLE": ("VALIDATION_FAILED", "The PDF cannot be read."),
    "TOO_MANY_PAGES": ("VALIDATION_FAILED", "The PDF has more than 500 pages."),
    "TOO_MUCH_TEXT": ("VALIDATION_FAILED", "The PDF holds more text than can be processed."),
    "TOO_SLOW": ("VALIDATION_FAILED", "Reading the PDF took too long."),
    "TOO_LARGE": ("BODY_TOO_LARGE", "The file is too large."),
    "NO_CASE": ("CONFLICT", "This case is closed."),
}
UNAVAILABLE: tuple[ErrorCode, str] = ("UNAVAILABLE", "Uploads are not available. Try again.")


async def upload(
    caller: Caller, intake: IntakeClient | None, case_id: UUID, content: AsyncIterable[bytes]
) -> Document:
    """The file is not read before the caller is allowed to add it to this case."""
    async with caller.case_transaction(case_id) as connection:
        await cases.writable_case(connection, case_id)
    if intake is None:
        raise AppError(*UNAVAILABLE)
    digest = hashlib.sha256()

    async def digested() -> AsyncIterator[bytes]:
        async for chunk in content:
            digest.update(chunk)
            yield chunk

    try:
        stored = await intake.upload(case_id, digested())
    except IntakeError as error:
        raise refusal(error) from None
    if stored.text_event_id is None:
        raise AssertionError("intake refuses a file that it could not read")
    async with caller.case_transaction(case_id) as connection:
        await audit.log(connection, case_id, "document.upload", "event", stored.event_id)
    return Document(
        event_id=stored.event_id,
        text_event_id=stored.text_event_id,
        pages=stored.pages,
        sha256=digest.hexdigest(),
    )


def refusal(error: IntakeError) -> AppError:
    code, message = REFUSALS.get(error.reason, UNAVAILABLE)
    details: dict[str, JsonValue] = {"reason": error.reason}
    if error.event_id:
        details["event_id"] = str(error.event_id)  # The original is stored as evidence.
    return AppError(code, message, details)
