"""X direct messages through the X Activity API. See docs/connectors/x.md."""

import base64
import hashlib
import hmac
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

import httpx
from pydantic import Field, SecretStr, ValidationError

from cybertrace.connectors.base import (
    MAX_ELEMENTS,
    AccountStatus,
    Challenge,
    Element,
    MalformedDeliveryError,
    ParsedEvent,
    PlatformError,
    PlatformPart,
    SendResult,
    canonical,
    fetch,
    not_accepted,
    read_json,
    refusal,
    same,
)
from cybertrace.domains.connections.schemas import CapabilityState, Operation

SIGNATURE_HEADERS = ("x-twitter-webhooks-signature-oauth2", "x-twitter-webhooks-signature")
# Only this shape is signed. So the answer can never be used as the signature of a delivery.
CRC_TOKEN = re.compile(r"[A-Za-z0-9_-]{48}")
STATUS_TIMEOUT_S = 10
Milliseconds = Annotated[str, Field(pattern=r"^[0-9]{1,14}$")]


class Filter(PlatformPart):
    user_id: str


class Payload(PlatformPart):
    direct_message_events: list[dict[str, object]]


class Data(PlatformPart):
    event_type: Literal["dm.received", "dm.sent"]
    filter: Filter
    payload: Payload


class Delivery(PlatformPart):
    data: Data


class Target(PlatformPart):
    recipient_id: str


class Written(PlatformPart):
    text: str


class Created(PlatformPart):
    sender_id: str
    target: Target
    message_data: Written


class DirectMessage(PlatformPart):
    type: Literal["message_create"]
    id: str
    created_timestamp: Milliseconds
    message_create: Created


class SentIds(PlatformPart):
    dm_event_id: str


class Sent(PlatformPart):
    data: SentIds


class User(PlatformPart):
    id: str
    username: str


class Me(PlatformPart):
    data: User


class XConnector:
    """The account reference is our numeric user ID. A thread is the other user's ID."""

    auth_method = "hmac_sha256_x"
    decoder_version = "x-1"
    reply_window: timedelta | None = None

    def __init__(
        self,
        http: httpx.AsyncClient,
        api_url: str,
        account_ref: str,
        token: SecretStr | None,
        client_secret: SecretStr | None,
    ) -> None:
        self.http = http
        self.url = f"{api_url.rstrip('/')}/2"
        self.account_ref = account_ref
        self.token = token
        self.client_secret = client_secret

    def signature(self, data: bytes, secret: SecretStr) -> str:
        key = secret.get_secret_value().encode()
        return "sha256=" + base64.b64encode(hmac.new(key, data, hashlib.sha256).digest()).decode()

    def verify(self, headers: Mapping[str, str], body: bytes) -> bool:
        if self.client_secret is None:
            return False
        expected = self.signature(body, self.client_secret)
        return any(same(expected, headers.get(name, "")) for name in SIGNATURE_HEADERS)

    def challenge(self, query: Mapping[str, str]) -> Challenge | None:
        token = query.get("crc_token", "")
        if self.client_secret is None or not CRC_TOKEN.fullmatch(token):
            return None
        answer = {"response_token": self.signature(token.encode(), self.client_secret)}
        return Challenge(canonical(answer), "application/json")

    def parse(self, body: bytes) -> list[Element]:
        try:
            data = Delivery.model_validate(read_json(body)).data
        except ValidationError as error:
            raise MalformedDeliveryError from error
        messages = data.payload.direct_message_events
        if len(messages) > MAX_ELEMENTS:
            raise MalformedDeliveryError
        ours = data.filter.user_id == self.account_ref and data.event_type == "dm.received"
        return [
            self.read_item(f"direct_message_events[{number}]", item, ours)
            for number, item in enumerate(messages)
        ]

    def read_item(self, path: str, item: dict[str, object], ours: bool) -> Element:
        try:
            message = DirectMessage.model_validate(item)
            created = message.message_create
            event = ParsedEvent(
                kind="message_received",
                provider_event_id=message.id,
                thread_ref=created.sender_id,
                message_ref=message.id,
                text=created.message_data.text,
                provider_time=datetime.fromtimestamp(int(message.created_timestamp) / 1000, UTC),
            )
        except (ValidationError, ValueError, OverflowError):
            return Element(path, canonical(item), None)
        received = (
            ours
            and created.sender_id != self.account_ref
            and created.target.recipient_id == self.account_ref
        )
        if not received:
            return Element(path, canonical(item), None, "unrouted_thread")
        return Element(path, canonical(item), event)

    async def send(self, thread_ref: str, text: str, timeout_s: float) -> SendResult:
        """Only the dispatcher calls this. No answer, or a server error, means unknown."""
        try:
            if not thread_ref.isdecimal():
                raise PlatformError("NOT_CONFIGURED")
            path = f"/dm_conversations/with/{thread_ref}/messages"
            body = await self.call("POST", path, timeout_s, {"text": text}, expected=201)
        except PlatformError as error:
            return not_accepted(error)
        try:
            message_ref = Sent.model_validate_json(body).data.dm_event_id
        except ValidationError:
            return SendResult("unknown", body, http_status=201, error_code="BAD_ANSWER")
        return SendResult("accepted", body, message_ref, 201)

    def capabilities(self) -> dict[Operation, CapabilityState]:
        """Direct messages need a paid or approved developer account."""
        return {
            "receive": "RESTRICTED",
            "send": "RESTRICTED",
            "edit_events": "UNVERIFIED",
            "delivery_status": "UNVERIFIED",
            "read_status": "UNVERIFIED",
            "history": "UNVERIFIED",
            "attachments": "UNVERIFIED",
        }

    async def status(self) -> AccountStatus:
        try:
            body = await self.call("GET", "/users/me", STATUS_TIMEOUT_S)
            user = Me.model_validate_json(body).data
        except PlatformError as error:
            return AccountStatus(working=False, error_code=error.code)
        except ValidationError:
            return AccountStatus(working=False, error_code="BAD_ANSWER")
        return AccountStatus(True, frozenset({user.id, user.username.lower()}))

    async def call(
        self,
        method: str,
        path: str,
        timeout_s: float,
        json_body: object = None,
        expected: int = 200,
    ) -> bytes:
        if self.token is None:
            raise PlatformError("NO_TOKEN")
        status, body = await fetch(
            self.http,
            method,
            f"{self.url}{path}",
            headers={"authorization": f"Bearer {self.token.get_secret_value()}"},
            json_body=json_body,
            timeout_s=timeout_s,
        )
        if status != expected:
            raise refusal(status, body)
        return body
