"""What every connector shares: the parsed shapes, one bounded call and what a failure means."""

import hashlib
import hmac
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Literal, Protocol

import httpx
from cybertrace_contracts.names import EventKind
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from cybertrace.domains.connections.schemas import CapabilityState, Operation

STORABLE = r"^[^\x00]*$"  # PostgreSQL cannot store NUL. Pydantic already refuses half characters.
Ref = Annotated[str, Field(min_length=1, max_length=200, pattern=STORABLE)]
Text = Annotated[str, Field(max_length=20_000, pattern=STORABLE)]
Time = Annotated[int, Field(strict=True, ge=0, le=253_402_300_799)]  # Seconds, up to year 9999.
Refusal = Literal["malformed", "unrouted_thread"]
DeliveryStatus = Literal["sent", "delivered", "read", "failed"]
MAX_ELEMENTS = 1_000
MAX_RESPONSE_BYTES = 20_000_000
# With these codes the platform did not take the message. After any other it may have.
NOT_SENT = frozenset(
    {
        "NOT_CONFIGURED",
        "NOT_REACHED",
        "NO_TOKEN",
        "REFUSED",
        "RATE_LIMITED",
        "REPLY_WINDOW_CLOSED",
        "TOO_LONG",
    }
)


class MalformedDeliveryError(Exception):
    """The delivery is authentic but cannot be read."""


class PlatformError(Exception):
    """A call that failed. It never holds the address, because that can contain a token."""

    def __init__(
        self,
        code: str,
        status: int | None = None,
        retry_after_s: int | None = None,
        body: bytes = b"",
    ) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        self.retry_after_s = retry_after_s
        self.body = body


class PlatformPart(BaseModel):
    """Part of what a platform sends. They add fields over time, so unknown ones are ignored."""

    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)


class ParsedEvent(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    kind: EventKind
    provider_event_id: Ref
    thread_ref: Ref
    message_ref: Ref | None
    text: Text | None
    provider_time: datetime | None


@dataclass(frozen=True)
class Element:
    """One item of a delivery. Without an event it cannot belong to a case; refusal says why."""

    path: str
    body: bytes
    event: ParsedEvent | None
    refusal: Refusal = "malformed"


@dataclass(frozen=True)
class SendResult:
    """unknown means the message may have been sent. It must never be sent again by itself."""

    outcome: Literal["accepted", "failed", "unknown"]
    response: bytes
    message_ref: str | None = None
    http_status: int | None = None
    error_code: str | None = None
    retry_after_s: int | None = None


@dataclass(frozen=True)
class AccountStatus:
    """What the platform says about the account that the stored secret belongs to."""

    working: bool
    account_refs: frozenset[str] = frozenset()
    error_code: str | None = None


@dataclass(frozen=True)
class Challenge:
    """The answer to a platform that asks whether a webhook address is ours."""

    body: bytes
    media_type: str


class Connector(Protocol):
    auth_method: str
    decoder_version: str
    reply_window: timedelta | None  # How long after a participant's message a reply is allowed.

    def verify(self, headers: Mapping[str, str], body: bytes) -> bool:
        """Whether the platform sent this request. The body is exactly what arrived."""
        ...

    def challenge(self, query: Mapping[str, str]) -> Challenge | None:
        """Nothing if the request is not the platform's own check of the webhook."""
        ...

    def parse(self, body: bytes) -> list[Element]:
        """Split a verified delivery. Raises MalformedDeliveryError if it cannot be read at all."""
        ...

    async def send(self, thread_ref: str, text: str, timeout_s: float) -> SendResult:
        """Only the dispatcher calls this."""
        ...

    def capabilities(self) -> dict[Operation, CapabilityState]: ...

    async def status(self) -> AccountStatus: ...


def canonical(value: object) -> bytes:
    """The same JSON value always gives the same bytes, whatever its spacing and order."""
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    except RecursionError as error:
        raise MalformedDeliveryError from error


def read_json(body: bytes) -> object:
    try:
        return json.loads(body)
    except (ValueError, RecursionError) as error:
        raise MalformedDeliveryError from error


def status_key(message_ref: str, status: DeliveryStatus) -> str:
    """The provider event ID of a delivery status, so that each status is stored once."""
    return f"{message_ref}:{status}"


def status_of(provider_event_id: str) -> str:
    return provider_event_id.rsplit(":", 1)[-1]


def sign(body: bytes, secret: SecretStr) -> str:
    """The signature of Meta and of the simulated platform: an HMAC of the exact bytes."""
    key = secret.get_secret_value().encode()
    return "sha256=" + hmac.new(key, body, hashlib.sha256).hexdigest()


def same(expected: str, sent: str) -> bool:
    """Compare without telling an attacker how much of it was right."""
    return hmac.compare_digest(expected.encode(), sent.encode())


async def fetch(
    http: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    timeout_s: float,
    headers: Mapping[str, str] | None = None,
    json_body: object = None,
) -> tuple[int, bytes]:
    """One call to a platform, with a limit on the size of the answer."""
    answer = bytearray()
    try:
        async with http.stream(
            method, url, headers=headers, json=json_body, timeout=timeout_s
        ) as response:
            async for chunk in response.aiter_bytes():
                answer += chunk
                if len(answer) > MAX_RESPONSE_BYTES:
                    raise PlatformError("BAD_ANSWER", response.status_code)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
        raise PlatformError("NOT_REACHED") from None  # Nothing was sent.
    except httpx.HTTPError:
        raise PlatformError("NO_ANSWER") from None
    return response.status_code, bytes(answer)


def refusal(status: int, body: bytes, retry_after_s: int | None = None) -> PlatformError:
    """What an answer that is not a success means. After a server error we cannot know."""
    if status >= 500 or status < 400:
        return PlatformError("SERVER_ERROR", status, body=body)
    code = "RATE_LIMITED" if status == 429 else "REFUSED"
    return PlatformError(code, status, retry_after_s, body)


def not_accepted(error: PlatformError) -> SendResult:
    return SendResult(
        "failed" if error.code in NOT_SENT else "unknown",
        error.body,
        http_status=error.status,
        error_code=error.code,
        retry_after_s=error.retry_after_s,
    )
