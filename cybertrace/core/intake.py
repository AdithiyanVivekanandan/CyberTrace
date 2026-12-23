"""How the API and the worker call intake: the internal address and its own secret."""

from collections.abc import AsyncIterable
from dataclasses import dataclass
from typing import Self
from uuid import UUID

import httpx
from pydantic import BaseModel, SecretStr, ValidationError

from cybertrace.core.config import IntakeAccess

MAX_DOCUMENT_BYTES = 20_000_000
TIMEOUT_S = 60.0  # Longer than the limits inside intake, so its own answer arrives.


class IntakeStored(BaseModel):
    event_id: UUID
    text_event_id: UUID | None
    pages: int | None


class IntakeRefusal(BaseModel):
    reason: str
    retry: bool = False
    event_id: UUID | None = None


SET_UP_FAULTS = ("NOT_ALLOWED", "BAD_REQUEST")
UNAVAILABLE = IntakeRefusal(reason="UNAVAILABLE", retry=True)


class IntakeError(Exception):
    """Intake did not take it. The reason is a code."""

    def __init__(self, refusal: IntakeRefusal) -> None:
        super().__init__(refusal.reason)
        self.reason = refusal.reason
        self.retry = refusal.retry
        self.event_id = refusal.event_id


@dataclass(frozen=True)
class IntakeClient:
    http: httpx.AsyncClient
    url: str
    secret: SecretStr

    @classmethod
    def configured(cls, http: httpx.AsyncClient, access: IntakeAccess) -> Self | None:
        """Nothing if no secret is set: uploads and approved pages are then off."""
        if access.intake_secret is None:
            return None
        return cls(http, access.intake_url, access.intake_secret)

    async def upload(self, case_id: UUID, content: AsyncIterable[bytes]) -> IntakeStored:
        return await self.post(f"/intake/documents?case_id={case_id}", content)

    async def fetch_source(self, source_id: UUID) -> IntakeStored:
        return await self.post(f"/intake/sources/{source_id}", None)

    async def post(self, path: str, content: AsyncIterable[bytes] | None) -> IntakeStored:
        headers = {"Authorization": f"Bearer {self.secret.get_secret_value()}"}
        try:
            response = await self.http.post(
                self.url + path, content=content, headers=headers, timeout=TIMEOUT_S
            )
            if response.status_code == 200:
                return IntakeStored.model_validate_json(response.content)
            refusal = IntakeRefusal.model_validate_json(response.content)
        except (httpx.HTTPError, ValidationError):
            raise IntakeError(UNAVAILABLE) from None
        # A wrong secret or a bad call is a set-up fault, which the user cannot act on.
        raise IntakeError(UNAVAILABLE if refusal.reason in SET_UP_FAULTS else refusal)
