"""Messenger Platform for a Facebook Page. See docs/connectors/messenger.md."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated

from pydantic import Field, ValidationError

from cybertrace.connectors.base import Element, ParsedEvent, PlatformPart, canonical
from cybertrace.connectors.meta import Entry, MetaConnector, element, unrouted
from cybertrace.domains.connections.schemas import CapabilityState, Operation

Milliseconds = Annotated[int, Field(strict=True, ge=0, le=253_402_300_799_000)]


class Party(PlatformPart):
    id: str


class Message(PlatformPart):
    mid: str
    text: str | None = None
    is_echo: bool = False
    is_deleted: bool = False


class Edit(PlatformPart):
    mid: str
    text: str | None = None
    num_edit: int


class Messaging(PlatformPart):
    sender: Party
    recipient: Party
    timestamp: Milliseconds
    message: Message | None = None
    message_edit: Edit | None = None


class Sent(PlatformPart):
    message_id: str


class MessengerConnector(MetaConnector):
    """The account reference is the Page ID. A thread is the sender's Page-scoped ID."""

    decoder_version = "messenger-1"
    object_name = "page"
    max_text = 2_000

    def read_entry(self, path: str, entry: Entry) -> Iterator[Element]:
        if not entry.messaging:
            yield element(path, entry.model_dump())
        for number, item in enumerate(entry.messaging):
            yield self.read_item(f"{path}.messaging[{number}]", entry.id, item)

    def read_item(self, path: str, account: str, item: dict[str, object]) -> Element:
        try:
            found = Messaging.model_validate(item)
            event = parse_event(found)
        except (ValidationError, ValueError, OverflowError):
            return element(path, item)
        echo = found.sender.id == self.account_ref or bool(found.message and found.message.is_echo)
        if echo or account != self.account_ref or found.recipient.id != self.account_ref:
            return unrouted(path, item)
        return Element(path, canonical(item), event)

    def payload(self, thread_ref: str, text: str) -> dict[str, object]:
        return {
            "recipient": {"id": thread_ref},
            "messaging_type": "RESPONSE",
            "message": {"text": text},
        }

    def sent_ref(self, body: bytes) -> str:
        return Sent.model_validate_json(body).message_id

    def capabilities(self) -> dict[Operation, CapabilityState]:
        """Until Meta approves the app, only people with a role on it can be reached."""
        return {
            "receive": "RESTRICTED",
            "send": "RESTRICTED",
            "edit_events": "SUPPORTED",
            "delivery_status": "UNVERIFIED",
            "read_status": "UNVERIFIED",
            "history": "UNVERIFIED",
            "attachments": "UNVERIFIED",
        }


def parse_event(found: Messaging) -> ParsedEvent | None:
    """A new message, an edit or a deletion. Nothing for any other kind of notice."""
    time = datetime.fromtimestamp(found.timestamp / 1000, UTC)
    if found.message_edit:
        edit = found.message_edit
        return ParsedEvent(
            kind="message_edited",
            provider_event_id=f"{edit.mid}:edit:{edit.num_edit}",
            thread_ref=found.sender.id,
            message_ref=edit.mid,
            text=edit.text,
            provider_time=time,
        )
    message = found.message
    if message is None:
        return None
    return ParsedEvent(
        kind="message_deleted" if message.is_deleted else "message_received",
        provider_event_id=f"{message.mid}:deleted" if message.is_deleted else message.mid,
        thread_ref=found.sender.id,
        message_ref=message.mid,
        text=None if message.is_deleted else message.text,
        provider_time=time,
    )
