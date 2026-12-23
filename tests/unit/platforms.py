"""One description of each platform, so that one set of checks can run on every connector.

The payloads follow the official documentation (see docs/connectors). They are fixtures: passing
with them says nothing about whether a platform works live.
"""

import base64
import hashlib
import hmac
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from pydantic import JsonValue, SecretStr

from cybertrace.connectors.base import Connector, sign
from cybertrace.connectors.registry import ApiUrls, Connectors
from cybertrace.core.secrets import SecretStore

ACCOUNT = "777"
THREAD = "1002"
SECRET = "planted-webhook-secret"  # noqa: S105 - a fake secret
TOKEN = "planted-platform-token"  # noqa: S105 - a fake token
VERIFY = "planted-verify-token"


def signed_like_meta(body: bytes) -> dict[str, str]:
    return {"x-hub-signature-256": sign(body, SecretStr(SECRET))}


def signed_like_x(body: bytes) -> dict[str, str]:
    digest = hmac.new(SECRET.encode(), body, hashlib.sha256).digest()
    return {"x-twitter-webhooks-signature-oauth2": "sha256=" + base64.b64encode(digest).decode()}


def whatsapp_value(number: str = ACCOUNT, **items: JsonValue) -> JsonValue:
    metadata: JsonValue = {"display_phone_number": "15550000000", "phone_number_id": number}
    return {"messaging_product": "whatsapp", "metadata": metadata, **items}


def whatsapp_message(sender: str = THREAD, text: str = "hello", key: str = "wamid.A") -> JsonValue:
    return {
        "from": sender,
        "id": key,
        "timestamp": "1766000000",
        "type": "text",
        "text": {"body": text},
    }


def whatsapp_delivery(*values: JsonValue) -> JsonValue:
    changes: list[JsonValue] = [{"field": "messages", "value": value} for value in values]
    return {"object": "whatsapp_business_account", "entry": [{"id": "900", "changes": changes}]}


def page_message(sender: str = THREAD, recipient: str = ACCOUNT, **message: JsonValue) -> JsonValue:
    return {
        "sender": {"id": sender},
        "recipient": {"id": recipient},
        "timestamp": 1_766_000_000_000,
        "message": {"mid": "mid.A", "text": "hello", **message},
    }


def page_delivery(*items: JsonValue, kind: str = "page", account: str = ACCOUNT) -> JsonValue:
    entry: JsonValue = {"id": account, "time": 1_766_000_000_000, "messaging": list(items)}
    return {"object": kind, "entry": [entry]}


def x_delivery(sender: str = THREAD, event_type: str = "dm.received") -> JsonValue:
    message: JsonValue = {
        "type": "message_create",
        "id": "500",
        "created_timestamp": "1766000000000",
        "message_create": {
            "sender_id": sender,
            "target": {"recipient_id": ACCOUNT},
            "message_data": {"text": "hello"},
        },
    }
    data: JsonValue = {
        "event_type": event_type,
        "filter": {"user_id": ACCOUNT},
        "payload": {"direct_message_events": [message]},
    }
    return {"data": data}


@dataclass(frozen=True)
class Platform:
    name: str
    signed: Callable[[bytes], dict[str, str]]
    delivery: JsonValue
    sent_status: int = 200
    sent: JsonValue = None
    account: JsonValue = None


TELEGRAM = Platform(
    "telegram",
    lambda body: {"x-telegram-bot-api-secret-token": SECRET},
    {
        "update_id": 1,
        "message": {
            "message_id": 5,
            "date": 1_766_000_000,
            "chat": {"id": int(THREAD), "type": "private"},
            "text": "hello",
        },
    },
    sent={"ok": True, "result": {"message_id": 42}},
    account={"ok": True, "result": {"id": int(ACCOUNT), "username": "shop_bot"}},
)
WHATSAPP = Platform(
    "whatsapp",
    signed_like_meta,
    whatsapp_delivery(whatsapp_value(messages=[whatsapp_message()])),
    sent={"messaging_product": "whatsapp", "messages": [{"id": "wamid.SENT"}]},
    account={"id": ACCOUNT},
)
MESSENGER = Platform(
    "messenger",
    signed_like_meta,
    page_delivery(page_message()),
    sent={"recipient_id": THREAD, "message_id": "mid.SENT"},
    account={"id": ACCOUNT},
)
INSTAGRAM = Platform(
    "instagram",
    signed_like_meta,
    page_delivery(page_message(), kind="instagram"),
    sent={"recipient_id": THREAD, "message_id": "mid.SENT"},
    account={"id": ACCOUNT},
)
X = Platform(
    "x",
    signed_like_x,
    x_delivery(),
    sent_status=201,
    sent={"data": {"dm_conversation_id": "1-2", "dm_event_id": "501"}},
    account={"data": {"id": ACCOUNT, "username": "Shop"}},
)
SIMULATED = Platform(
    "simulated",
    lambda body: {"x-simulated-signature-256": sign(body, SecretStr(SECRET))},
    {
        "elements": [
            {
                "kind": "message_received",
                "event_id": "1",
                "thread_ref": THREAD,
                "message_ref": "m-1",
                "text": "hello",
                "sent_at": "2026-12-20T10:00:00Z",
            }
        ]
    },
)
REAL = [TELEGRAM, WHATSAPP, MESSENGER, INSTAGRAM, X]  # Those that call a platform.
ALL = [SIMULATED, *REAL]


@dataclass
class Network:
    """Answers every call the same way and keeps what was asked."""

    answer: Callable[[httpx.Request], httpx.Response]
    requests: list[httpx.Request] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answer(request)


def answering(status: int, body: object) -> Network:
    return Network(lambda request: httpx.Response(status, json=body))


def failing(error: type[httpx.HTTPError]) -> Network:
    def answer(request: httpx.Request) -> httpx.Response:
        raise error(str(request.url))

    return Network(answer)


def secrets_in(folder: Path, *missing: str) -> SecretStore:
    for purpose, value in {"token": TOKEN, "webhook": SECRET, "verify": VERIFY}.items():
        if purpose not in missing:
            (folder / f"shop_{purpose}").write_text(value)
    return SecretStore(folder)


def connector(
    platform: Platform, secrets: SecretStore, network: Network | None = None, account: str = ACCOUNT
) -> Connector:
    transport = httpx.MockTransport((network or answering(500, {})).handle)
    connectors = Connectors(httpx.AsyncClient(transport=transport), secrets, ApiUrls())
    opened = connectors.open(platform.name, "shop", account)
    assert opened is not None
    return opened


def raw(payload: JsonValue) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode()
