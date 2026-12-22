"""The simulated platform: signed batches of messages, edits and deletions."""

import hashlib
import hmac
from collections.abc import Mapping
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr, ValidationError

from cybertrace.connectors.base import (
    AccountStatus,
    Element,
    MalformedDeliveryError,
    ParsedEvent,
    Ref,
    SendResult,
    Text,
    canonical,
    read_json,
)
from cybertrace.domains.connections.schemas import CapabilityState, Operation

SIGNATURE_HEADER = "x-simulated-signature-256"


class SimulatedEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["message_received", "message_edited", "message_deleted"]
    event_id: Ref
    thread_ref: Ref
    message_ref: Ref
    text: Text | None = None
    sent_at: AwareDatetime


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    elements: Annotated[list[object], Field(min_length=1, max_length=100)]


def sign(body: bytes, secret: SecretStr) -> str:
    """The same scheme as Meta: an HMAC of the exact bytes."""
    return (
        "sha256=" + hmac.new(secret.get_secret_value().encode(), body, hashlib.sha256).hexdigest()
    )


class SimulatedConnector:
    auth_method = "hmac_sha256"
    decoder_version = "simulated-1"

    def __init__(self, secret: SecretStr | None) -> None:
        self.secret = secret

    def verify(self, headers: Mapping[str, str], body: bytes) -> bool:
        sent = headers.get(SIGNATURE_HEADER, "")
        return self.secret is not None and hmac.compare_digest(
            sign(body, self.secret).encode(), sent.encode()
        )

    def parse(self, body: bytes) -> list[Element]:
        try:
            batch = Batch.model_validate(read_json(body))
        except ValidationError as error:
            raise MalformedDeliveryError from error
        return [
            Element(f"elements[{number}]", canonical(item), parse_event(item))
            for number, item in enumerate(batch.elements)
        ]

    async def send(self, thread_ref: str, text: str, timeout_s: float) -> SendResult:
        reference = f"sim-{uuid4()}"
        return SendResult("accepted", canonical({"message_ref": reference}), reference, 200)

    def capabilities(self) -> dict[Operation, CapabilityState]:
        return {
            "receive": "SUPPORTED",
            "send": "SUPPORTED",
            "edit_events": "SUPPORTED",
            "history": "UNSUPPORTED",
            "attachments": "UNSUPPORTED",
            "delivery_status": "UNSUPPORTED",
            "read_status": "UNSUPPORTED",
        }

    async def status(self) -> AccountStatus:
        return AccountStatus(working=self.secret is not None)


def parse_event(item: object) -> ParsedEvent | None:
    try:
        event = SimulatedEvent.model_validate(item)
    except ValidationError:
        return None
    return ParsedEvent(
        kind=event.kind,
        provider_event_id=event.event_id,
        thread_ref=event.thread_ref,
        message_ref=event.message_ref,
        text=event.text,
        provider_time=event.sent_at,
    )
