"""What WhatsApp, Messenger and Instagram share. Checked against
https://developers.facebook.com on 2026-12-23; see docs/connectors.
"""

from collections.abc import Iterator, Mapping
from datetime import timedelta

import httpx
from pydantic import Field, SecretStr, ValidationError

from cybertrace.connectors.base import (
    MAX_ELEMENTS,
    AccountStatus,
    Challenge,
    Element,
    MalformedDeliveryError,
    PlatformError,
    PlatformPart,
    SendResult,
    canonical,
    fetch,
    not_accepted,
    read_json,
    refusal,
    same,
    sign,
)
from cybertrace.domains.connections.schemas import CapabilityState, Operation

GRAPH_VERSION = "v27.0"
SIGNATURE_HEADER = "x-hub-signature-256"
REPLY_WINDOW = timedelta(hours=24)
MAX_CHALLENGE = 200
WINDOW_CLOSED = 131047
RATE_LIMITS = frozenset({4, 613, 80007, 130429, 131056})
STATUS_TIMEOUT_S = 10


class Entry(PlatformPart):
    id: str
    changes: list[dict[str, object]] = Field(default_factory=list)
    messaging: list[dict[str, object]] = Field(default_factory=list)


class Envelope(PlatformPart):
    object: str
    entry: list[Entry]


class Failure(PlatformPart):
    code: int


class Failed(PlatformPart):
    error: Failure


class Node(PlatformPart):
    id: str


class MetaConnector:
    """A subclass says which object its deliveries are about, how to read them and how to send."""

    auth_method = "hmac_sha256_meta"
    reply_window: timedelta | None = REPLY_WINDOW
    decoder_version: str
    object_name: str
    max_text: int

    def __init__(
        self,
        http: httpx.AsyncClient,
        api_url: str,
        account_ref: str,
        token: SecretStr | None,
        app_secret: SecretStr | None,
        verify_token: SecretStr | None,
    ) -> None:
        self.http = http
        self.url = f"{api_url.rstrip('/')}/{GRAPH_VERSION}"
        self.account_ref = account_ref
        self.token = token
        self.app_secret = app_secret
        self.verify_token = verify_token

    def verify(self, headers: Mapping[str, str], body: bytes) -> bool:
        sent = headers.get(SIGNATURE_HEADER, "")
        return self.app_secret is not None and same(sign(body, self.app_secret), sent)

    def challenge(self, query: Mapping[str, str]) -> Challenge | None:
        answer = query.get("hub.challenge", "")
        if (
            self.verify_token is None
            or query.get("hub.mode") != "subscribe"
            or not same(self.verify_token.get_secret_value(), query.get("hub.verify_token", ""))
            or not 0 < len(answer) <= MAX_CHALLENGE
        ):
            return None
        return Challenge(answer.encode(), "text/plain")

    def parse(self, body: bytes) -> list[Element]:
        """One delivery can hold several entries, changes and messages for several threads."""
        try:
            envelope = Envelope.model_validate(read_json(body))
        except ValidationError as error:
            raise MalformedDeliveryError from error
        if envelope.object != self.object_name:
            raise MalformedDeliveryError
        elements: list[Element] = []
        for number, entry in enumerate(envelope.entry):
            for element in self.read_entry(f"entry[{number}]", entry):
                if len(elements) == MAX_ELEMENTS:
                    raise MalformedDeliveryError
                elements.append(element)
        return elements

    def read_entry(self, path: str, entry: Entry) -> Iterator[Element]:
        raise NotImplementedError

    def payload(self, thread_ref: str, text: str) -> dict[str, object]:
        raise NotImplementedError

    def sent_ref(self, body: bytes) -> str:
        """The ID of the sent message. Raises ValidationError if the answer has none."""
        raise NotImplementedError

    def capabilities(self) -> dict[Operation, CapabilityState]:
        raise NotImplementedError

    def length(self, text: str) -> int:
        return len(text)

    async def send(self, thread_ref: str, text: str, timeout_s: float) -> SendResult:
        """Only the dispatcher calls this. No answer, or a server error, means unknown."""
        try:
            if self.length(text) > self.max_text:
                raise PlatformError("TOO_LONG")
            body = await self.call("POST", "/messages", timeout_s, self.payload(thread_ref, text))
        except PlatformError as error:
            return not_accepted(error)
        try:
            message_ref = self.sent_ref(body)
        except ValidationError:
            return SendResult("unknown", body, http_status=200, error_code="BAD_ANSWER")
        return SendResult("accepted", body, message_ref, 200)

    async def status(self) -> AccountStatus:
        try:
            node = Node.model_validate_json(await self.call("GET", "?fields=id", STATUS_TIMEOUT_S))
        except PlatformError as error:
            return AccountStatus(working=False, error_code=error.code)
        except ValidationError:
            return AccountStatus(working=False, error_code="BAD_ANSWER")
        return AccountStatus(True, frozenset({node.id}))

    async def call(
        self, method: str, path: str, timeout_s: float, json_body: object = None
    ) -> bytes:
        """A call about our own account. Its ID is part of the address, so it must be a number."""
        if self.token is None:
            raise PlatformError("NO_TOKEN")
        if not self.account_ref.isdecimal():
            raise PlatformError("NOT_CONFIGURED")
        status, body = await fetch(
            self.http,
            method,
            f"{self.url}/{self.account_ref}{path}",
            headers={"authorization": f"Bearer {self.token.get_secret_value()}"},
            json_body=json_body,
            timeout_s=timeout_s,
        )
        if status != 200:
            raise meta_refusal(status, body)
        return body


def meta_refusal(status: int, body: bytes) -> PlatformError:
    """Meta says in its own code why a request was refused."""
    try:
        code = Failed.model_validate_json(body).error.code
    except ValidationError:
        code = None
    if 400 <= status < 500:
        if code == WINDOW_CLOSED:
            return PlatformError("REPLY_WINDOW_CLOSED", status, body=body)
        if code in RATE_LIMITS:
            return PlatformError("RATE_LIMITED", status, body=body)
    return refusal(status, body)


def element(path: str, item: object) -> Element:
    """An item that cannot belong to a case. It is noted by its digest only."""
    return Element(path, canonical(item), None)


def unrouted(path: str, item: object) -> Element:
    """An item of another account, or our own message coming back."""
    return Element(path, canonical(item), None, "unrouted_thread")
