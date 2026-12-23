"""WhatsApp Cloud API. See docs/connectors/whatsapp.md."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from cybertrace.connectors.base import (
    DeliveryStatus,
    Element,
    ParsedEvent,
    PlatformPart,
    canonical,
    status_key,
)
from cybertrace.connectors.meta import Entry, MetaConnector, element, unrouted
from cybertrace.domains.connections.schemas import CapabilityState, Operation

Seconds = Annotated[str, Field(pattern=r"^[0-9]{1,11}$")]


class Metadata(PlatformPart):
    phone_number_id: str


class Value(PlatformPart):
    metadata: Metadata
    messages: list[dict[str, object]] = Field(default_factory=list)
    statuses: list[dict[str, object]] = Field(default_factory=list)


class Change(PlatformPart):
    field: Literal["messages"]
    value: Value


class Written(PlatformPart):
    body: str


class Media(PlatformPart):
    caption: str | None = None


class Message(PlatformPart):
    """from is left out when a user has a username and Meta does not give the number."""

    sender: str | None = Field(default=None, alias="from")
    from_user_id: str | None = None
    id: str
    timestamp: Seconds
    text: Written | None = None
    image: Media | None = None
    video: Media | None = None
    document: Media | None = None


class Status(PlatformPart):
    id: str
    status: DeliveryStatus | Literal["played"]
    timestamp: Seconds
    recipient_id: str | None = None
    recipient_user_id: str | None = None


class SentId(PlatformPart):
    id: str


class Sent(PlatformPart):
    messages: Annotated[list[SentId], Field(min_length=1)]


class WhatsAppConnector(MetaConnector):
    """The account reference is the phone number ID. A thread is the participant's number."""

    decoder_version = "whatsapp-1"
    object_name = "whatsapp_business_account"
    max_text = 4_096

    def read_entry(self, path: str, entry: Entry) -> Iterator[Element]:
        for number, item in enumerate(entry.changes):
            place = f"{path}.changes[{number}]"
            try:
                value = Change.model_validate(item).value
            except ValidationError:
                yield element(place, item)
                continue
            found = [("messages", n, m, parse_message) for n, m in enumerate(value.messages)]
            found += [("statuses", n, s, parse_status) for n, s in enumerate(value.statuses)]
            if not found:
                yield element(place, item)
            for name, index, part, parse in found:
                where = f"{place}.value.{name}[{index}]"
                # One app can have several numbers, and all of them post to one address.
                if value.metadata.phone_number_id != self.account_ref:
                    yield unrouted(where, part)
                else:
                    yield Element(where, canonical(part), parse(part))

    def payload(self, thread_ref: str, text: str) -> dict[str, object]:
        recipient = "to" if thread_ref.isdecimal() else "recipient"
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            recipient: thread_ref,
            "type": "text",
            "text": {"preview_url": False, "body": text},
        }

    def sent_ref(self, body: bytes) -> str:
        return Sent.model_validate_json(body).messages[0].id

    def capabilities(self) -> dict[Operation, CapabilityState]:
        """Sending is restricted to 24 hours after the participant's last message."""
        return {
            "receive": "SUPPORTED",
            "send": "RESTRICTED",
            "delivery_status": "SUPPORTED",
            "read_status": "SUPPORTED",
            "edit_events": "UNVERIFIED",
            "history": "UNVERIFIED",
            "attachments": "UNVERIFIED",
        }


def parse_message(item: object) -> ParsedEvent | None:
    try:
        message = Message.model_validate(item)
        captions = [m.caption for m in (message.image, message.video, message.document) if m]
        return ParsedEvent(
            kind="message_received",
            provider_event_id=message.id,
            thread_ref=message.sender or message.from_user_id or "",
            message_ref=message.id,
            text=message.text.body if message.text else next(iter(captions), None),
            provider_time=datetime.fromtimestamp(int(message.timestamp), UTC),
        )
    except (ValidationError, ValueError, OverflowError):
        return None


def parse_status(item: object) -> ParsedEvent | None:
    try:
        status = Status.model_validate(item)
        return ParsedEvent(
            kind="delivery_status",
            # A voice message that was played was read.
            provider_event_id=status_key(
                status.id, "read" if status.status == "played" else status.status
            ),
            thread_ref=status.recipient_id or status.recipient_user_id or "",
            message_ref=status.id,
            text=None,
            provider_time=datetime.fromtimestamp(int(status.timestamp), UTC),
        )
    except (ValidationError, ValueError, OverflowError):
        return None
