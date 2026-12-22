import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal, Protocol

from cybertrace_contracts.names import EventKind
from pydantic import BaseModel, ConfigDict, Field

from cybertrace.domains.connections.schemas import CapabilityState, Operation

STORABLE = r"^[^\x00]*$"  # PostgreSQL cannot store NUL. Pydantic already refuses half characters.
Ref = Annotated[str, Field(min_length=1, max_length=200, pattern=STORABLE)]
Text = Annotated[str, Field(max_length=20_000, pattern=STORABLE)]
Refusal = Literal["malformed", "unrouted_thread"]


class MalformedDeliveryError(Exception):
    """The delivery is authentic but cannot be read."""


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


class Connector(Protocol):
    auth_method: str
    decoder_version: str

    def verify(self, headers: Mapping[str, str], body: bytes) -> bool:
        """Whether the platform sent this request. The body is exactly what arrived."""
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
