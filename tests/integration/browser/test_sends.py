"""An enquiry from the API, through the gate and the dispatcher, into a real browser."""

import asyncio
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import JsonValue, SecretStr

from cybertrace.core.browser import BrowserClient
from cybertrace.core.http import create_http_client
from cybertrace.dispatcher.service import Dispatcher
from cybertrace.shops.app import CHAT_REPLY, FORM_REPLY
from tests.conftest import PostgresServer
from tests.integration.api.conftest import Api
from tests.integration.api.test_requests import check_error
from tests.integration.api.world import send
from tests.integration.browser.conftest import MESSAGE, SECRET, Open, Served
from tests.integration.dispatch.harness import (
    FakeConnectors,
    FakePlatform,
    forget_sends,
    held,
)
from tests.integration.evidence import relay_all, with_engines
from tests.integration.scene import Scene
from tests.integration.worker.harness import ScriptedModel, drain, real_steps, reply, rows

REPLIES = {"form": FORM_REPLY, "chat": CHAT_REPLY}


@pytest.fixture(autouse=True)
def only_own_sends(migrated_server: PostgresServer) -> None:
    forget_sends(migrated_server)


@dataclass
class Enquiry:
    api: Api
    token: str
    case: str
    engagement_id: str
    scene: Scene

    def send(self, text: str = MESSAGE, key: str | None = None) -> httpx.Response:
        thread = self.thread()
        path = f"{self.case}/threads/{thread['thread_id']}/manual-replies"
        body: dict[str, JsonValue] = {"text": text, "expected_epoch": 2}
        return send(self.api, self.token, "POST", path, body, key)

    def thread(self) -> dict[str, str]:
        answer = send(self.api, self.token, "GET", f"{self.case}/threads")
        (found,) = answer.json()["items"]
        return dict(found)

    def dispatches(self) -> list[tuple[str, str, str | None]]:
        return rows(
            self.scene,
            "SELECT kind, status, reconcile_note FROM chat.dispatches WHERE case_id = %s",
        )


def enquiry(api: Api, served: Served, actions: tuple[str, ...] = ("web_enquiry",)) -> Enquiry:
    """A live case with a consenting participant and an approved route to the shop's page."""
    user = api.add_user()
    with api.admin() as admin:
        admin.execute(
            "UPDATE control.users SET role = 'supervisor' WHERE user_id = %s", (user.user_id,)
        )
    token = api.log_in(user)

    def post(path: str, body: dict[str, JsonValue], status: int = 201) -> dict[str, str]:
        answer = send(api, token, "POST", path, body)
        assert answer.status_code == status, answer.text
        return dict(answer.json())

    account: dict[str, JsonValue] = {
        "provider": "website",
        "label": "Shop",
        "account_ref": served.origin,
        "receive_mode": "browser",
    }
    connection = post("/v1/connections", account)
    assert (connection["environment"], connection["auth_state"]) == ("authorized_test", "CONNECTED")
    case = post("/v1/cases", {"case_ref": f"W-{uuid4()}", "title": "Shop", "workspace": "live"})
    base = f"/v1/cases/{case['case_id']}"
    now = datetime.now(UTC)
    consent: dict[str, JsonValue] = {
        "label": "Shop",
        "consent_ref": "OWN-DEMO-SHOP",
        "consent_at": (now - timedelta(days=1)).isoformat(),
    }
    participant = post(base + "/participants", consent)
    scope: dict[str, JsonValue] = {
        "participant_id": participant["participant_id"],
        "connection_id": connection["connection_id"],
        "objective": "Ask about the table",
        "reply_allowed": True,
        "allowed_actions": list(actions),
        "expires_at": (now + timedelta(days=1)).isoformat(),
    }
    engagement = post(base + "/engagements", scope)
    path = f"{base}/engagements/{engagement['engagement_id']}"
    post(path + "/commands", {"command": "approve", "expected_epoch": 1}, 200)
    post(path + "/routes", {"provider_thread_ref": served.page})
    with api.admin() as admin:
        row = admin.execute(
            "SELECT tenant_id FROM control.cases WHERE case_id = %s", (case["case_id"],)
        ).fetchone()
    assert row
    unused = uuid4()
    scene = Scene(
        api.database,
        row[0],
        user.user_id,
        UUID(case["case_id"]),
        unused,
        unused,
        unused,
        unused,
        served.page,
    )
    return Enquiry(api, token, base, engagement["engagement_id"], scene)


def dispatch(server: PostgresServer, browser_url: str | None) -> int:
    async def work(engines: Mapping) -> int:  # type: ignore[type-arg]
        async with create_http_client() as http:
            browser = BrowserClient(http, browser_url, SecretStr(SECRET)) if browser_url else None
            connectors = FakeConnectors(FakePlatform())
            return await Dispatcher(engines, connectors, browser=browser).run_once()

    return with_engines(server, "dispatcher", work)


def evidence(made: Enquiry) -> list[tuple]:  # type: ignore[type-arg]
    with made.scene.evidence_db() as admin:
        return admin.execute(
            "SELECT e.kind, e.direction, e.origin, e.canonical_text,"
            " array_agg(a.kind ORDER BY a.kind) FILTER (WHERE a.kind IS NOT NULL)"
            " FROM capture.events e LEFT JOIN capture.artifacts a USING (event_id)"
            " WHERE e.case_id = %s GROUP BY e.event_id ORDER BY e.captured_at, e.kind",
            (made.scene.case_id,),
        ).fetchall()


@pytest.mark.parametrize("kind", ["form", "chat"])
def test_an_enquiry_is_sent_and_the_reply_recorded(
    api: Api, open_shop: Open, browser_url: str, migrated_server: PostgresServer, kind: str
) -> None:
    served = open_shop(kind)
    made = enquiry(api, served)
    assert made.send(key="once").status_code == 202
    assert made.send(key="once").status_code == 202  # A repeated request queues nothing new.

    assert dispatch(migrated_server, browser_url) == 1
    assert dispatch(migrated_server, browser_url) == 0

    assert served.shop.enquiries == [MESSAGE]
    assert made.dispatches() == [("web_form", "ACCEPTED", None)]
    stored = evidence(made)
    snapshots = [row for row in stored if row[0] == "page_snapshot"]
    assert [row[4] for row in snapshots] == [["html_snapshot", "screenshot"]] * 2
    (reply,) = [row for row in stored if row[0] == "web_reply_received"]
    assert reply[1:3] == ("inbound", "participant")
    assert REPLIES[kind] in reply[3]
    assert [row[0] for row in stored if row[0].startswith("outbound")] == [
        "outbound_intent",
        "outbound_result",
    ]
    relay_all(migrated_server)
    drain(migrated_server, real_steps())
    turns = send(
        api, made.token, "GET", f"{made.case}/threads/{made.thread()['thread_id']}/turns"
    ).json()
    assert any(REPLIES[kind] in (turn["text"] or "") for turn in turns["items"])


def test_an_engagement_that_allows_no_enquiry_sends_none(
    api: Api, open_shop: Open, browser_url: str, migrated_server: PostgresServer
) -> None:
    served = open_shop("form")
    made = enquiry(api, served, actions=("web_chat",))
    assert made.send().status_code == 202

    dispatch(migrated_server, browser_url)

    assert served.shop.enquiries == []
    assert made.dispatches() == [("web_form", "CANCELED", "NOT_ALLOWED")]


def test_a_pause_stops_a_waiting_enquiry(
    api: Api, open_shop: Open, browser_url: str, migrated_server: PostgresServer
) -> None:
    served = open_shop("form")
    made = enquiry(api, served)
    assert made.send().status_code == 202
    pause: dict[str, JsonValue] = {"command": "pause", "expected_epoch": 2}
    path = f"{made.case}/engagements/{made.engagement_id}/commands"
    assert send(api, made.token, "POST", path, pause).status_code == 200

    dispatch(migrated_server, browser_url)

    assert served.shop.enquiries == []
    assert [row[1] for row in made.dispatches()] == ["CANCELED"]


def test_without_a_browser_nothing_is_sent(
    api: Api, open_shop: Open, migrated_server: PostgresServer
) -> None:
    served = open_shop("form")
    made = enquiry(api, served)
    assert made.send().status_code == 202

    dispatch(migrated_server, None)

    assert made.dispatches() == [("web_form", "CANCELED", "NO_CONNECTOR")]


def test_a_captcha_fails_the_send_and_says_why(
    api: Api, open_shop: Open, browser_url: str, migrated_server: PostgresServer
) -> None:
    served = open_shop("form")
    made = enquiry(api, replace(served, page=served.origin + "/captcha"))
    assert made.send().status_code == 202

    dispatch(migrated_server, browser_url)

    assert made.dispatches() == [("web_form", "FAILED", None)]
    attempt = rows(
        made.scene, "SELECT outcome, error_code FROM chat.dispatch_attempts WHERE case_id = %s"
    )
    assert attempt == [("failed", "CAPTCHA")]
    assert [row[0] for row in evidence(made) if row[0] == "page_snapshot"] == ["page_snapshot"]


@pytest.mark.parametrize(
    "page", ["http://127.0.0.1:1/contact", "https://example.com/contact", "contact", "http://"]
)
def test_a_route_must_be_a_page_of_the_shop(api: Api, open_shop: Open, page: str) -> None:
    served = open_shop("form")
    made = enquiry(api, served)
    path = f"{made.case}/engagements/{made.engagement_id}/routes"

    answer = send(api, made.token, "POST", path, {"provider_thread_ref": page})

    check_error(answer, 422, "VALIDATION_FAILED")


@pytest.mark.parametrize(
    "origin", ["shop.example", "https://shop.example/contact", "ftp://shop.example", "https://a@b"]
)
def test_a_website_connection_is_named_by_its_origin(api: Api, origin: str) -> None:
    user = api.add_user()
    with api.admin() as admin:
        admin.execute(
            "UPDATE control.users SET role = 'supervisor' WHERE user_id = %s", (user.user_id,)
        )
    body: dict[str, JsonValue] = {
        "provider": "website",
        "label": "Shop",
        "account_ref": origin,
        "receive_mode": "browser",
    }

    answer = send(api, api.log_in(user), "POST", "/v1/connections", body)

    assert answer.status_code == 422, answer.text


@pytest.fixture
def browser_process() -> Iterator[tuple[str, subprocess.Popen[bytes]]]:
    """The browser as it really runs: a process of its own, with no database settings."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
    environment = {name: value for name, value in os.environ.items() if "DATABASE" not in name}
    environment |= {
        "CYBERTRACE_ENVIRONMENT": "dev",
        "CYBERTRACE_BROWSER_SECRET": SECRET,
        "CYBERTRACE_BROWSER_PORT": str(port),
    }
    process = subprocess.Popen(
        [sys.executable, "-m", "cybertrace.browser"], env=environment, stderr=subprocess.DEVNULL
    )
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            assert process.poll() is None
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.05)
        yield f"http://127.0.0.1:{port}", process
    finally:
        process.kill()
        process.wait(timeout=20)


def chromium_of(process: subprocess.Popen[bytes]) -> list[int]:
    """The Chromium processes that descend from the browser process."""
    children: dict[int, list[int]] = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            parent = int(stat.read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError):
            continue
        children.setdefault(parent, []).append(int(stat.parent.name))
    found, pending = [], [process.pid]
    while pending:
        for child in children.get(pending.pop(), []):
            pending.append(child)
            try:
                if "chrom" in Path(f"/proc/{child}/exe").readlink().name:
                    found.append(child)
            except OSError:
                continue
    return found


@pytest.mark.parametrize("victim", ["process", "chromium"])
def test_a_browser_killed_during_a_submit_leaves_unknown_and_no_second_enquiry(
    api: Api,
    open_shop: Open,
    migrated_server: PostgresServer,
    browser_process: tuple[str, "subprocess.Popen[bytes]"],
    victim: str,
) -> None:
    url, process = browser_process
    served = open_shop("form", delay_s=4)
    made = enquiry(api, served)
    assert made.send().status_code == 202

    async def run() -> None:
        sending = asyncio.create_task(asyncio.to_thread(dispatch, migrated_server, url))
        assert await asyncio.to_thread(served.shop.received.wait, 60)  # The shop has it.
        if victim == "process":
            process.kill()
        else:
            running = chromium_of(process)
            assert running
            for pid in running:
                os.kill(pid, signal.SIGKILL)
        await sending

    asyncio.run(run())

    assert made.dispatches() == [("web_form", "UNKNOWN", None)]
    assert held(made.scene)
    assert dispatch(migrated_server, url) == 0
    assert served.shop.enquiries == [MESSAGE]


@pytest.mark.parametrize(
    ("allowed", "sent", "status"),
    [
        (("web_enquiry", "web_chat"), 2, ("web_chat", "ACCEPTED", None)),
        (("web_enquiry",), 1, ("web_chat", "CANCELED", "NOT_ALLOWED")),
    ],
)
def test_the_agents_follow_up_goes_through_review_and_the_web_chat_scope(
    api: Api,
    open_shop: Open,
    browser_url: str,
    migrated_server: PostgresServer,
    allowed: tuple[str, ...],
    sent: int,
    status: tuple[str, str, str | None],
) -> None:
    served = open_shop("chat")
    made = enquiry(api, served, actions=allowed)
    assert made.send().status_code == 202
    dispatch(migrated_server, browser_url)
    relay_all(migrated_server)
    follow_up = "Which company is selling this?"
    drain(migrated_server, real_steps(ScriptedModel(reply("draft", follow_up))))
    assert served.shop.enquiries == [MESSAGE]  # Automatic sending is off: it waits for a person.
    waiting = send(api, made.token, "GET", f"{made.case}/proposals?status=NEEDS_REVIEW")
    (proposal,) = waiting.json()["items"]
    decision: dict[str, JsonValue] = {
        "decision": "approve",
        "expected_epoch": 2,
        "draft_sha256": proposal["draft_sha256"],
    }
    path = f"{made.case}/proposals/{proposal['proposal_id']}/reviews"
    approved = send(api, made.token, "POST", path, decision)
    assert approved.status_code == 201, approved.text

    dispatch(migrated_server, browser_url)

    assert served.shop.enquiries == [MESSAGE, follow_up][:sent]
    assert status in made.dispatches()
