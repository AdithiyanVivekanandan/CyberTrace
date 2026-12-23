import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from pydantic import JsonValue, SecretStr
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from cybertrace.capture.app import create_app
from cybertrace.connectors.base import sign
from cybertrace.connectors.simulated import SIGNATURE_HEADER
from cybertrace.core.config import CaptureSettings
from tests.conftest import PostgresServer
from tests.integration.scene import Scene, add_scene
from tests.serving import serve

TOKEN = "123456:planted-bot-token"  # noqa: S105 - a fake token
WEBHOOK_SECRET = "planted-webhook-secret"  # noqa: S105 - a fake secret
VERIFY_TOKEN = "planted-verify-token"  # noqa: S105 - a fake token


@dataclass
class FakeTelegram:
    """Keeps updates until a poll confirms them with a higher offset, as the real one does."""

    updates: list[dict[str, JsonValue]] = field(default_factory=list)
    calls: list[tuple[str, dict[str, JsonValue]]] = field(default_factory=list)
    answers: list[Response] = field(default_factory=list)

    def app(self) -> Starlette:
        return Starlette(routes=[Route("/bot{token}/{method}", self.answer, methods=["POST"])])

    async def answer(self, request: Request) -> Response:
        method = request.path_params["method"]
        parameters = json.loads(await request.body())
        self.calls.append((method, parameters))
        if self.answers:
            return self.answers.pop(0)
        if request.path_params["token"] != TOKEN:
            return JSONResponse({"ok": False, "error_code": 401}, 401)
        if method == "getUpdates":
            offset = parameters.get("offset", 0)
            self.updates = [item for item in self.updates if int(str(item["update_id"])) >= offset]
            return JSONResponse({"ok": True, "result": self.updates[:100]})
        if method == "getMe":
            return JSONResponse({"ok": True, "result": {"id": 77, "username": "Test_Bot"}})
        if method == "sendMessage":
            return JSONResponse({"ok": True, "result": {"message_id": 900}})
        return JSONResponse({"ok": True, "result": True})


@pytest.fixture
def telegram() -> FakeTelegram:
    return FakeTelegram()


@pytest.fixture
def telegram_url(telegram: FakeTelegram) -> Iterator[str]:
    with serve(telegram.app()) as url:
        yield url


@pytest.fixture(scope="session")
def secrets_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("secrets")
    (folder / "test_bot_token").write_text(TOKEN + "\n")
    (folder / "test_bot_webhook").write_text(WEBHOOK_SECRET + "\n")
    (folder / "test_bot_verify").write_text(VERIFY_TOKEN + "\n")
    return folder


@pytest.fixture(scope="session")
def capture_url(migrated_server: PostgresServer, secrets_dir: Path) -> Iterator[str]:
    settings = CaptureSettings(secrets_dir=secrets_dir)
    with serve(create_app(settings, migrated_server.settings())) as url:
        yield url


@pytest.fixture
def telegram_scene(migrated_server: PostgresServer) -> Scene:
    return add_scene(migrated_server, "telegram", "webhook")


@pytest.fixture
def simulated_scene(migrated_server: PostgresServer) -> Scene:
    return add_scene(migrated_server)


def update(
    update_id: int,
    text: str = "வணக்கம் 😀",
    chat: int = 1001,
    message_id: int = 5,
    edited: int | None = None,
    **changes: JsonValue,
) -> dict[str, JsonValue]:
    message: dict[str, JsonValue] = {
        "message_id": message_id,
        "date": 1_766_000_000,
        "chat": {"id": chat, "type": "private", "first_name": "A"},
        "from": {"id": chat, "is_bot": False, "first_name": "A"},
        "text": text,
        **changes,
    }
    if edited is not None:
        message["edit_date"] = edited
    return {"update_id": update_id, "message" if edited is None else "edited_message": message}


def post_update(url: str, connection_id: UUID, body: bytes | JsonValue) -> httpx.Response:
    content = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
    headers = {"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET}
    return httpx.post(f"{url}/hooks/{connection_id}", content=content, headers=headers, timeout=20)


def element(event_id: str, text: str | None, thread: str = "1001", **changes: str) -> JsonValue:
    return {
        "kind": "message_received",
        "event_id": event_id,
        "thread_ref": thread,
        "message_ref": f"m-{event_id}",
        "text": text,
        "sent_at": "2026-12-20T10:00:00Z",
        **changes,
    }


def post_batch(url: str, connection_id: UUID, *elements: JsonValue) -> httpx.Response:
    body = json.dumps({"elements": list(elements)}, ensure_ascii=False).encode()
    headers = {SIGNATURE_HEADER: sign(body, SecretStr(WEBHOOK_SECRET))}
    return httpx.post(f"{url}/hooks/{connection_id}", content=body, headers=headers, timeout=20)


def count(scene: Scene, table: str) -> int:
    """Rows of one evidence table that belong to this scene's connection."""
    queries = {
        "receipts": "SELECT count(*) FROM capture.receipts WHERE connection_id = %s",
        "events": "SELECT count(*) FROM capture.events WHERE connection_id = %s",
        "deliveries": "SELECT count(*) FROM capture.receipt_events WHERE connection_id = %s",
        "rejections": "SELECT count(*) FROM capture.rejections WHERE connection_id = %s",
        "outbox": "SELECT count(*) FROM transport.outbox o JOIN capture.events e"
        " ON e.event_id = o.event_id WHERE e.connection_id = %s",
    }
    with scene.evidence_db() as admin:
        row = admin.execute(queries[table], (scene.connection_id,)).fetchone()
    assert row
    return int(row[0])


def counts(scene: Scene) -> dict[str, int]:
    tables = ("receipts", "events", "deliveries", "outbox", "rejections")
    return {table: count(scene, table) for table in tables}


def stored(receipts: int, events: int, rejections: int = 0) -> dict[str, int]:
    """What counts() returns when every receipt holds one element."""
    return {
        "receipts": receipts,
        "events": events,
        "deliveries": receipts,
        "outbox": events,
        "rejections": rejections,
    }
