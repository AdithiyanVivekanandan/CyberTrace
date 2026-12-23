"""The same checks on every connector, then what is particular to each platform."""

import asyncio
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from pydantic import JsonValue

from cybertrace.connectors.base import (
    AccountStatus,
    Connector,
    Element,
    MalformedDeliveryError,
    SendResult,
    status_of,
)
from tests.unit.platforms import (
    ACCOUNT,
    ALL,
    INSTAGRAM,
    MESSENGER,
    REAL,
    THREAD,
    TOKEN,
    VERIFY,
    WHATSAPP,
    Network,
    Platform,
    X,
    answering,
    connector,
    failing,
    page_delivery,
    page_message,
    raw,
    secrets_in,
    whatsapp_delivery,
    whatsapp_message,
    whatsapp_value,
    x_delivery,
)

META = [WHATSAPP, MESSENGER, INSTAGRAM]


def name_of(platform: Platform) -> str:
    return platform.name


def send(found: Connector, text: str = "Go on.") -> SendResult:
    return asyncio.run(found.send(THREAD, text, 5))


def status(found: Connector) -> AccountStatus:
    return asyncio.run(found.status())


def events(found: Connector, payload: JsonValue) -> list[Element]:
    return found.parse(raw(payload))


@pytest.mark.parametrize("platform", ALL, ids=name_of)
def test_only_a_delivery_signed_with_our_secret_is_accepted(
    platform: Platform, tmp_path: Path
) -> None:
    found = connector(platform, secrets_in(tmp_path))
    body = raw(platform.delivery)
    headers = platform.signed(body)
    assert found.verify(headers, body)
    assert not found.verify({}, body)
    assert not found.verify({name: value + "0" for name, value in headers.items()}, body)
    (tmp_path / "other").mkdir()
    unset = connector(platform, secrets_in(tmp_path / "other", "webhook"))
    assert not unset.verify(headers, body)


@pytest.mark.parametrize("platform", ALL, ids=name_of)
def test_a_message_becomes_one_event_of_its_thread(platform: Platform, tmp_path: Path) -> None:
    [element] = events(connector(platform, secrets_in(tmp_path)), platform.delivery)
    assert element.event is not None
    event = element.event
    assert (event.kind, event.thread_ref, event.text) == ("message_received", THREAD, "hello")
    assert event.message_ref
    assert event.provider_event_id
    assert event.provider_time is not None
    assert event.provider_time.tzinfo is not None


@pytest.mark.parametrize("platform", ALL, ids=name_of)
@pytest.mark.parametrize("body", [b"not json", b"[]", b"{}", b'{"entry": 1, "object": "page"}'])
def test_what_cannot_be_read_becomes_no_event(
    platform: Platform, body: bytes, tmp_path: Path
) -> None:
    found = connector(platform, secrets_in(tmp_path))
    try:
        elements = found.parse(body)
    except MalformedDeliveryError:
        return
    assert all(element.event is None for element in elements)


@pytest.mark.parametrize("platform", ALL, ids=name_of)
def test_receiving_and_sending_are_declared(platform: Platform, tmp_path: Path) -> None:
    declared = connector(platform, secrets_in(tmp_path)).capabilities()
    assert declared["receive"] in ("SUPPORTED", "RESTRICTED")
    assert declared["send"] in ("SUPPORTED", "RESTRICTED")


@pytest.mark.parametrize("platform", REAL, ids=name_of)
def test_an_accepted_send_names_the_sent_message(platform: Platform, tmp_path: Path) -> None:
    network = answering(platform.sent_status, platform.sent)
    result = send(connector(platform, secrets_in(tmp_path), network))
    assert result.outcome == "accepted"
    assert result.message_ref
    [request] = network.requests
    assert TOKEN in str(request.url) + request.headers.get("authorization", "")


@pytest.mark.parametrize("platform", REAL, ids=name_of)
@pytest.mark.parametrize(
    ("network", "outcome", "code"),
    [
        (lambda: answering(400, {}), "failed", "REFUSED"),
        (lambda: answering(429, {}), "failed", "RATE_LIMITED"),
        (lambda: answering(502, {}), "unknown", "SERVER_ERROR"),
        (lambda: failing(httpx.ConnectError), "failed", "NOT_REACHED"),
        (lambda: failing(httpx.ReadTimeout), "unknown", "NO_ANSWER"),
    ],
)
def test_a_send_that_may_have_happened_is_never_failed(
    platform: Platform,
    network: Callable[[], Network],
    outcome: str,
    code: str,
    tmp_path: Path,
) -> None:
    result = send(connector(platform, secrets_in(tmp_path), network()))
    assert (result.outcome, result.error_code) == (outcome, code)
    assert TOKEN not in repr(result)


@pytest.mark.parametrize("platform", REAL, ids=name_of)
def test_a_success_without_a_message_id_is_unknown(platform: Platform, tmp_path: Path) -> None:
    network = answering(platform.sent_status, {"ok": True})
    result = send(connector(platform, secrets_in(tmp_path), network))
    assert (result.outcome, result.error_code) == ("unknown", "BAD_ANSWER")


@pytest.mark.parametrize("platform", REAL, ids=name_of)
def test_without_a_token_nothing_is_called(platform: Platform, tmp_path: Path) -> None:
    network = answering(platform.sent_status, platform.sent)
    found = connector(platform, secrets_in(tmp_path, "token"), network)
    result = send(found)
    assert (result.outcome, result.error_code) == ("failed", "NO_TOKEN")
    assert status(found) == AccountStatus(working=False, error_code="NO_TOKEN")
    assert not network.requests


@pytest.mark.parametrize("platform", REAL, ids=name_of)
def test_the_account_of_a_token_is_reported(platform: Platform, tmp_path: Path) -> None:
    found = connector(platform, secrets_in(tmp_path), answering(200, platform.account))
    answer = status(found)
    assert answer.working
    assert ACCOUNT in answer.account_refs
    refused = connector(platform, secrets_in(tmp_path), answering(401, {}))
    assert status(refused) == AccountStatus(working=False, error_code="REFUSED")


@pytest.mark.parametrize("platform", META, ids=name_of)
def test_meta_gets_its_challenge_back_only_with_our_token(
    platform: Platform, tmp_path: Path
) -> None:
    found = connector(platform, secrets_in(tmp_path))
    query = {"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "1158201444"}
    answer = found.challenge(query)
    assert answer is not None
    assert answer.body == b"1158201444"
    for wrong in ({"hub.verify_token": "guess"}, {"hub.mode": "no"}, {"hub.challenge": "9" * 201}):
        assert found.challenge(query | wrong) is None
    assert found.challenge({}) is None


@pytest.mark.parametrize("platform", ALL, ids=name_of)
def test_only_meta_limits_when_a_reply_may_be_sent(platform: Platform, tmp_path: Path) -> None:
    window = connector(platform, secrets_in(tmp_path)).reply_window
    assert window == (timedelta(hours=24) if platform in META else None)


def test_x_answers_only_a_well_formed_challenge(tmp_path: Path) -> None:
    found = connector(X, secrets_in(tmp_path))
    token = "a" * 48
    answer = found.challenge({"crc_token": token})
    assert answer is not None
    signature = X.signed(token.encode())["x-twitter-webhooks-signature-oauth2"]
    assert json.loads(answer.body) == {"response_token": signature}
    # Anything else could be the body of a delivery, and the answer its signature.
    for wrong in ('{"data": {}}', "a" * 47, "a" * 49, "a" * 47 + "{", ""):
        assert found.challenge({"crc_token": wrong}) is None


def test_one_whatsapp_delivery_holds_several_threads_numbers_and_statuses(tmp_path: Path) -> None:
    played: JsonValue = {
        "id": "wamid.OUT",
        "status": "played",
        "timestamp": "1766000100",
        "recipient_user_id": "IN.123",
    }
    payload = whatsapp_delivery(
        whatsapp_value(messages=[whatsapp_message(), whatsapp_message("2002", "hi", "wamid.B")]),
        whatsapp_value("999", messages=[whatsapp_message(key="wamid.C")]),
        whatsapp_value(statuses=[played]),
    )
    elements = events(connector(WHATSAPP, secrets_in(tmp_path)), payload)
    assert [(e.event.thread_ref if e.event else e.refusal) for e in elements] == [
        THREAD,
        "2002",
        "unrouted_thread",  # Another number of the same app.
        "IN.123",
    ]
    assert len({element.path for element in elements}) == 4
    read = elements[-1].event
    assert read is not None
    assert (read.kind, read.message_ref, read.text) == ("delivery_status", "wamid.OUT", None)
    assert status_of(read.provider_event_id) == "read"
    assert read.provider_time == datetime.fromtimestamp(1_766_000_100, UTC)


def test_whatsapp_reaches_a_user_without_a_number_by_their_id(tmp_path: Path) -> None:
    network = answering(200, WHATSAPP.sent)
    found = connector(WHATSAPP, secrets_in(tmp_path), network)
    asyncio.run(found.send("IN.123", "Go on.", 5))
    asyncio.run(found.send("919999999999", "Go on.", 5))
    first, second = (json.loads(request.content) for request in network.requests)
    assert first["recipient"] == "IN.123"
    assert "to" not in first
    assert second["to"] == "919999999999"


@pytest.mark.parametrize(
    ("status_code", "meta_code", "outcome", "code"),
    [
        (400, 131047, "failed", "REPLY_WINDOW_CLOSED"),
        (400, 130429, "failed", "RATE_LIMITED"),
        (500, 131047, "unknown", "SERVER_ERROR"),
    ],
)
def test_meta_says_why_it_refused(
    status_code: int, meta_code: int, outcome: str, code: str, tmp_path: Path
) -> None:
    network = answering(status_code, {"error": {"code": meta_code}})
    result = send(connector(WHATSAPP, secrets_in(tmp_path), network))
    assert (result.outcome, result.error_code) == (outcome, code)


@pytest.mark.parametrize("platform", META, ids=name_of)
def test_an_account_that_is_not_a_number_is_never_put_in_an_address(
    platform: Platform, tmp_path: Path
) -> None:
    network = answering(200, platform.sent)
    found = connector(platform, secrets_in(tmp_path), network, account="../me")
    assert send(found).error_code == "NOT_CONFIGURED"
    assert not network.requests


def test_instagram_counts_bytes_not_characters(tmp_path: Path) -> None:
    network = answering(200, INSTAGRAM.sent)
    found = connector(INSTAGRAM, secrets_in(tmp_path), network)
    assert send(found, "க" * 334).error_code == "TOO_LONG"  # 334 letters, 1002 bytes.
    assert not network.requests
    assert send(found, "a" * 1_000).outcome == "accepted"


@pytest.mark.parametrize("platform", [MESSENGER, INSTAGRAM], ids=name_of)
def test_our_own_and_other_accounts_messages_are_not_events(
    platform: Platform, tmp_path: Path
) -> None:
    kind = "page" if platform is MESSENGER else "instagram"
    found = connector(platform, secrets_in(tmp_path))
    mixed = page_delivery(
        page_message(ACCOUNT, THREAD, is_echo=True),
        page_message(recipient="888"),
        page_message(),
        kind=kind,
    )
    refused = [element.refusal for element in events(found, mixed) if element.event is None]
    assert refused == ["unrouted_thread", "unrouted_thread"]
    elsewhere = page_delivery(page_message(), kind=kind, account="888")
    assert [element.event for element in events(found, elsewhere)] == [None]


def test_messenger_edits_and_instagram_deletions_point_at_the_message(tmp_path: Path) -> None:
    edit: JsonValue = {
        "sender": {"id": THREAD},
        "recipient": {"id": ACCOUNT},
        "timestamp": 1_766_000_000_000,
        "message_edit": {"mid": "mid.A", "text": "changed", "num_edit": 2},
    }
    secrets = secrets_in(tmp_path)
    [edited] = events(connector(MESSENGER, secrets), page_delivery(edit))
    deletion = page_delivery(page_message(is_deleted=True), kind="instagram")
    [deleted] = events(connector(INSTAGRAM, secrets), deletion)
    assert edited.event is not None
    assert deleted.event is not None
    assert (edited.event.kind, edited.event.message_ref, edited.event.text) == (
        "message_edited",
        "mid.A",
        "changed",
    )
    assert edited.event.provider_event_id == "mid.A:edit:2"
    assert (deleted.event.kind, deleted.event.message_ref, deleted.event.text) == (
        "message_deleted",
        "mid.A",
        None,
    )


def test_x_ignores_our_own_messages(tmp_path: Path) -> None:
    found = connector(X, secrets_in(tmp_path))
    for payload in (x_delivery(ACCOUNT), x_delivery(event_type="dm.sent")):
        assert [element.event for element in events(found, payload)] == [None]
