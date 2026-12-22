"""What each answer to a send means. A message that may have been sent is never `failed`."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from cybertrace.connectors.base import SendResult
from cybertrace.connectors.telegram import TelegramConnector
from cybertrace.core.secrets import SecretStore


def send(handler: httpx.MockTransport, *, has_token: bool = True) -> SendResult:
    async def run() -> SendResult:
        async with httpx.AsyncClient(transport=handler) as http:
            secret = SecretStr("1:fake") if has_token else None
            connector = TelegramConnector(http, "https://telegram.example", secret, None)
            return await connector.send("1001", "கடை *not bold*", 5)

    return asyncio.run(run())


def failing(error: type[httpx.HTTPError]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error("https://telegram.example/bot1:fake/")

    return httpx.MockTransport(handler)


def answering(status: int, body: object) -> httpx.MockTransport:
    return httpx.MockTransport(lambda request: httpx.Response(status, json=body))


def test_an_accepted_message_is_sent_as_plain_text() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 42}})

    result = send(httpx.MockTransport(handler))
    assert (result.outcome, result.message_ref, result.http_status) == ("accepted", "42", 200)
    assert json.loads(result.response) == {"ok": True, "result": {"message_id": 42}}
    [request] = requests
    assert request.url.path == "/bot1:fake/sendMessage"
    assert json.loads(request.content) == {
        "chat_id": 1001,
        "text": "கடை *not bold*",
        "link_preview_options": {"is_disabled": True},
    }


@pytest.mark.parametrize(
    ("handler", "outcome", "code"),
    [
        (answering(400, {"ok": False}), "failed", "REFUSED"),
        (answering(403, {"ok": False}), "failed", "REFUSED"),
        (answering(429, {"parameters": {"retry_after": 7}}), "failed", "RATE_LIMITED"),
        (failing(httpx.ConnectError), "failed", "NOT_REACHED"),
        (failing(httpx.ReadTimeout), "unknown", "NO_ANSWER"),
        (failing(httpx.WriteError), "unknown", "NO_ANSWER"),
        (failing(httpx.RemoteProtocolError), "unknown", "NO_ANSWER"),
        (answering(502, "bad gateway"), "unknown", "SERVER_ERROR"),
        (answering(200, {"ok": True}), "unknown", "BAD_ANSWER"),
    ],
)
def test_send_outcomes(handler: httpx.MockTransport, outcome: str, code: str) -> None:
    result = send(handler)
    assert (result.outcome, result.error_code) == (outcome, code)
    assert result.retry_after_s == (7 if code == "RATE_LIMITED" else None)


def test_without_a_token_nothing_is_sent() -> None:
    result = send(failing(httpx.ConnectError), has_token=False)
    assert (result.outcome, result.error_code) == ("failed", "NO_TOKEN")


def test_secrets_are_read_from_their_own_files_only(tmp_path: Path) -> None:
    store = SecretStore(tmp_path / "secrets")
    store.folder.mkdir()
    (tmp_path / "other_token").write_text("outside")
    (store.folder / "shop_bot_token").write_text(" planted \n")
    (store.folder / "empty_token").write_text("\n")
    found = store.read("shop_bot", "token")
    assert found is not None
    assert found.get_secret_value() == "planted"
    assert "planted" not in repr(found)
    for reference in ("shop_bot_x", "empty", "../other", "/etc/passwd", "", None):
        assert store.read(reference, "token") is None
    assert store.read("shop_bot", "webhook") is None
