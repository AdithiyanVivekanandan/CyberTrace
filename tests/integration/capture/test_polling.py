"""Polling Telegram: the cursor moves only after the evidence is committed."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from starlette.responses import JSONResponse, Response

from cybertrace.capture.poll import NotPolledError, poll_once
from cybertrace.capture.service import Capture
from cybertrace.connectors.base import MalformedDeliveryError, PlatformError
from cybertrace.connectors.registry import ApiUrls, Connectors
from cybertrace.core.http import create_http_client
from cybertrace.core.secrets import SecretStore
from cybertrace.db.engines import process_pools
from tests.conftest import PostgresServer
from tests.integration.capture.conftest import FakeTelegram, count, counts, stored, update
from tests.integration.scene import Scene, add_scene


@dataclass
class Poller:
    scene: Scene
    secrets_dir: Path
    url: str

    def run[Result](self, work: Callable[[Capture], Awaitable[Result]]) -> Result:
        async def with_capture() -> Result:
            engines = process_pools("capture", self.scene.server.settings())
            try:
                async with create_http_client() as http:
                    connectors = Connectors(
                        http, SecretStore(self.secrets_dir), ApiUrls(telegram=self.url)
                    )
                    return await work(Capture(engines, connectors))
            finally:
                for engine in engines.values():
                    await engine.dispose()

        return asyncio.run(with_capture())

    def poll(self) -> int:
        return self.run(lambda capture: poll_once(capture, self.scene.connection_id, wait_s=0))

    def cursor(self) -> str | None:
        with self.scene.case_db() as admin:
            row = admin.execute(
                "SELECT cursor FROM channel.poll_cursors WHERE connection_id = %s",
                (self.scene.connection_id,),
            ).fetchone()
        return row[0] if row else None


@pytest.fixture
def poller(migrated_server: PostgresServer, secrets_dir: Path, telegram_url: str) -> Poller:
    return Poller(add_scene(migrated_server, "telegram", "polling"), secrets_dir, telegram_url)


def test_updates_are_stored_and_then_confirmed(poller: Poller, telegram: FakeTelegram) -> None:
    telegram.updates = [update(7, "a"), update(8, "b", message_id=6)]
    assert poller.poll() == 2
    assert (poller.cursor(), len(telegram.updates)) == ("9", 2)  # Confirmed by the next poll.
    assert poller.poll() == 0
    assert telegram.updates == []
    assert telegram.calls[0][1] == {
        "timeout": 0,
        "allowed_updates": ["message", "edited_message"],
    }
    assert telegram.calls[1][1]["offset"] == 9
    assert (count(poller.scene, "receipts"), count(poller.scene, "events")) == (1, 2)
    with poller.scene.evidence_db() as admin:
        [(raw, method)] = admin.execute(
            "SELECT raw_bytes, auth_method FROM capture.receipts WHERE connection_id = %s",
            (poller.scene.connection_id,),
        ).fetchall()
    assert json.loads(raw)["result"] == [update(7, "a"), update(8, "b", message_id=6)]
    assert method == "bot_token_poll"


def test_a_crash_before_the_cursor_moves_repeats_nothing(
    poller: Poller, telegram: FakeTelegram, monkeypatch: pytest.MonkeyPatch
) -> None:
    telegram.updates = [update(7)]

    async def crash(*_: object) -> None:
        raise RuntimeError

    with monkeypatch.context() as patch:
        patch.setattr(Capture, "move_poll_cursor", crash)
        with pytest.raises(RuntimeError):
            poller.poll()
    assert poller.cursor() is None
    assert poller.poll() == 1
    assert counts(poller.scene) == stored(receipts=2, events=1)


def test_a_failed_commit_confirms_nothing(
    poller: Poller, telegram: FakeTelegram, monkeypatch: pytest.MonkeyPatch
) -> None:
    telegram.updates = [update(7)]

    async def crash(*_: object) -> None:
        raise RuntimeError

    with monkeypatch.context() as patch:
        patch.setattr("cybertrace.capture.repo.insert_delivery", crash)
        for _ in range(2):
            with pytest.raises(RuntimeError):
                poller.poll()
    assert (poller.cursor(), len(telegram.updates)) == (None, 1)
    assert counts(poller.scene) == stored(receipts=0, events=0)
    assert poller.poll() == 1
    assert counts(poller.scene) == stored(receipts=1, events=1)


def test_strangers_are_left_out_and_do_not_block_the_rest(
    poller: Poller, telegram: FakeTelegram
) -> None:
    telegram.updates = [update(7, "planted", chat=5), update(8, "ours"), {"update_id": 9}]
    assert poller.poll() == 3
    assert poller.cursor() == "10"
    assert counts(poller.scene) == stored(receipts=1, events=1, rejections=2)
    with poller.scene.evidence_db() as admin:
        [(form, raw)] = admin.execute(
            "SELECT evidence_form, raw_bytes FROM capture.receipts WHERE connection_id = %s",
            (poller.scene.connection_id,),
        ).fetchall()
    assert form == "filtered_projection"
    assert b"planted" not in raw


def test_an_old_cursor_is_not_used(poller: Poller, telegram: FakeTelegram) -> None:
    """After a quiet week Telegram numbers start anywhere. A higher cursor would drop messages."""
    telegram.updates = [update(5_000)]
    poller.poll()
    with poller.scene.case_db() as admin:
        admin.execute(
            "UPDATE channel.poll_cursors SET updated_at = now() - interval '6 days'"
            " WHERE connection_id = %s",
            (poller.scene.connection_id,),
        )
    telegram.updates = [update(20, "after a quiet week", message_id=6)]
    assert poller.poll() == 1
    assert "offset" not in telegram.calls[-1][1]
    assert (count(poller.scene, "events"), poller.cursor()) == (2, "21")


@pytest.mark.parametrize(
    ("answer", "error", "code"),
    [
        (JSONResponse({"ok": False}, 401), PlatformError, "REFUSED"),
        (JSONResponse({"ok": False}, 409), PlatformError, "REFUSED"),
        (JSONResponse({"parameters": {"retry_after": 3}}, 429), PlatformError, "RATE_LIMITED"),
        (Response("<html>", 502), PlatformError, "SERVER_ERROR"),
        (Response("<html>"), MalformedDeliveryError, ""),
        (JSONResponse({"ok": False, "result": []}), MalformedDeliveryError, ""),
    ],
)
def test_a_failed_poll_changes_nothing(
    poller: Poller,
    telegram: FakeTelegram,
    answer: Response,
    error: type[Exception],
    code: str,
) -> None:
    telegram.answers = [answer]
    with pytest.raises(error) as raised:
        poller.poll()
    assert str(raised.value) == code
    assert poller.cursor() is None
    assert counts(poller.scene) == stored(receipts=0, events=0)


def test_what_may_not_be_polled(poller: Poller, telegram_scene: Scene) -> None:
    webhook = Poller(telegram_scene, poller.secrets_dir, poller.url)
    with poller.scene.case_db() as admin:
        admin.execute(
            "UPDATE channel.connections SET auth_state = 'DISCONNECTED' WHERE connection_id = %s",
            (poller.scene.connection_id,),
        )
    for refused in (webhook, poller):
        with pytest.raises(NotPolledError):
            refused.poll()
    with pytest.raises(Exception, match="CT403"):
        webhook.run(lambda capture: capture.move_poll_cursor(webhook.scene.connection_id, "1"))
