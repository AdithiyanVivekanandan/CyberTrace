"""A second platform end to end: webhook, reply, delivery statuses, reply window and going live.

The platform is a stand-in. Nothing here shows that WhatsApp works; it shows what we do if it does.
"""

import asyncio
import json
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from pydantic import JsonValue, SecretStr
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from cybertrace.admin import AdminError, record_round_trip
from cybertrace.connectors.base import sign
from cybertrace.connectors.registry import ApiUrls, Connectors
from cybertrace.core.http import create_http_client
from cybertrace.core.secrets import SecretStore
from cybertrace.db.logins import Database
from cybertrace.dispatcher.service import Dispatcher
from tests.conftest import PostgresServer
from tests.integration.capture.conftest import VERIFY_TOKEN, WEBHOOK_SECRET, count
from tests.integration.dispatch.harness import change, forget_sends, sends
from tests.integration.evidence import relay_all, with_engines
from tests.integration.scene import Scene, add_scene
from tests.integration.worker.harness import ScriptedModel, drain, real_steps, reply, rows
from tests.processes import environment
from tests.serving import serve
from tests.unit.platforms import page_message, raw, whatsapp_delivery, whatsapp_message

PARTICIPANT = "919999999999"


@dataclass
class FakeGraph:
    """Accepts every message. during runs while the caller still waits for the answer."""

    sent: list[tuple[str, JsonValue]] = field(default_factory=list)
    message_ids: list[str] = field(default_factory=list)
    during: Callable[[str], None] | None = None

    def app(self) -> Starlette:
        path = "/v27.0/{account}"
        return Starlette(
            routes=[
                Route(path + "/messages", self.send, methods=["POST"]),
                Route(path, self.read, methods=["GET"]),
            ]
        )

    async def send(self, request: Request) -> JSONResponse:
        self.sent.append((request.path_params["account"], await request.json()))
        message_id = f"wamid.{uuid4()}"
        self.message_ids.append(message_id)
        if self.during:
            await asyncio.to_thread(self.during, message_id)
        return JSONResponse({"messages": [{"id": message_id}]})

    async def read(self, request: Request) -> JSONResponse:
        return JSONResponse({"id": request.path_params["account"]})


@dataclass(frozen=True)
class WhatsApp:
    scene: Scene
    number: str  # The phone number ID of the connection.
    url: str  # Where this connection's webhook is.

    def post(self, payload: JsonValue) -> httpx.Response:
        body = raw(payload)
        headers = {"x-hub-signature-256": sign(body, SecretStr(WEBHOOK_SECRET))}
        return httpx.post(self.url, content=body, headers=headers, timeout=20)

    def delivery(self, **items: JsonValue) -> JsonValue:
        metadata: JsonValue = {"phone_number_id": self.number}
        value: JsonValue = {"messaging_product": "whatsapp", "metadata": metadata, **items}
        return whatsapp_delivery(value)

    def status(self, message_id: str, status: str) -> None:
        found: JsonValue = {
            "id": message_id,
            "status": status,
            "timestamp": str(int(time.time())),
            "recipient_id": PARTICIPANT,
        }
        assert self.post(self.delivery(statuses=[found])).status_code == 200

    def says(self, text: str, age: timedelta = timedelta()) -> None:
        """The participant writes, the relay runs and the worker proposes a reply."""
        message = whatsapp_message(PARTICIPANT, text, f"wamid.{uuid4()}")
        assert isinstance(message, dict)
        message["timestamp"] = str(int(time.time() - age.total_seconds()))
        assert self.post(self.delivery(messages=[message])).status_code == 200
        relay_all(self.scene.server)
        drain(self.scene.server, real_steps(ScriptedModel(reply("draft", "Which company?"))))


@pytest.fixture
def whatsapp(capture_url: str, migrated_server: PostgresServer, auto_send: None) -> WhatsApp:
    forget_sends(migrated_server)
    scene = add_scene(migrated_server, "whatsapp", "webhook", thread_ref=PARTICIPANT)
    number = str(scene.connection_id.int)[:15]
    with scene.case_db() as admin:
        admin.execute(
            "UPDATE channel.connections SET account_ref = %s WHERE connection_id = %s",
            (number, scene.connection_id),
        )
    change(
        scene,
        "UPDATE control.engagements SET allowed_actions = '{auto_reply,ask_questions}'"
        " WHERE case_id = %s",
    )
    return WhatsApp(scene, number, f"{capture_url}/hooks/{scene.connection_id}")


@pytest.fixture
def graph() -> FakeGraph:
    return FakeGraph()


@pytest.fixture
def graph_url(graph: FakeGraph) -> Iterator[str]:
    with serve(graph.app()) as url:
        yield url


def dispatch(server: PostgresServer, secrets_dir: Path, graph_url: str) -> None:
    async def run(engines: Mapping) -> None:  # type: ignore[type-arg]
        async with create_http_client() as http:
            connectors = Connectors(http, SecretStore(secrets_dir), ApiUrls(graph=graph_url))
            await Dispatcher(engines, connectors).run_once()

    with_engines(server, "dispatcher", run)


def delivery_statuses(scene: Scene) -> list[str]:
    query = "SELECT status FROM chat.delivery_events WHERE case_id = %s ORDER BY status"
    return [row[0] for row in rows(scene, query)]


def live(scene: Scene) -> bool:
    query = "SELECT verified_live_at IS NOT NULL FROM channel.connections WHERE connection_id = %s"
    return bool(rows(scene, query, scene.connection_id)[0][0])


def test_the_platform_gets_its_challenge_only_with_our_token(
    whatsapp: WhatsApp, capture_url: str, migrated_server: PostgresServer
) -> None:
    query = {"hub.mode": "subscribe", "hub.verify_token": VERIFY_TOKEN, "hub.challenge": "42"}
    answer = httpx.get(whatsapp.url, params=query)
    assert (answer.status_code, answer.text) == (200, "42")
    refused = httpx.get(whatsapp.url, params=query | {"hub.verify_token": "guess"})
    assert (refused.status_code, refused.content) == (403, b"")
    assert count(whatsapp.scene, "rejections") == 1
    telegram = add_scene(migrated_server, "telegram", "webhook")
    assert (
        httpx.get(f"{capture_url}/hooks/{telegram.connection_id}", params=query).status_code == 403
    )
    assert httpx.get(f"{capture_url}/hooks/{uuid4()}", params=query).status_code == 403


def test_one_delivery_is_split_and_only_what_is_in_scope_is_kept(whatsapp: WhatsApp) -> None:
    ours = whatsapp_message(PARTICIPANT, "in scope", f"wamid.{uuid4()}")
    stranger = whatsapp_message("911111111111", "planted-stranger", f"wamid.{uuid4()}")
    elsewhere: JsonValue = {
        "messaging_product": "whatsapp",
        "metadata": {"phone_number_id": "999"},
        "messages": [whatsapp_message(PARTICIPANT, "planted-other-number", f"wamid.{uuid4()}")],
    }
    payload = whatsapp.delivery(messages=[ours, stranger])
    assert isinstance(payload, dict)
    payload["entry"][0]["changes"].append({"field": "messages", "value": elsewhere})  # type: ignore[index, call-overload, union-attr]
    assert whatsapp.post(payload).status_code == 200
    with whatsapp.scene.evidence_db() as admin:
        texts = admin.execute(
            "SELECT canonical_text FROM capture.events WHERE connection_id = %s",
            (whatsapp.scene.connection_id,),
        ).fetchall()
        [(form, stored)] = admin.execute(
            "SELECT evidence_form, raw_bytes FROM capture.receipts WHERE connection_id = %s",
            (whatsapp.scene.connection_id,),
        ).fetchall()
    assert texts == [("in scope",)]
    assert form == "filtered_projection"
    assert b"planted" not in bytes(stored)
    assert count(whatsapp.scene, "rejections") == 2


def test_a_reply_goes_out_and_statuses_only_move_it_forward(
    whatsapp: WhatsApp, secrets_dir: Path, graph: FakeGraph, graph_url: str
) -> None:
    whatsapp.says("hello")
    dispatch(whatsapp.scene.server, secrets_dir, graph_url)
    assert sends(whatsapp.scene) == [("ACCEPTED", None)]
    [(account, sent)] = graph.sent
    assert account == whatsapp.number
    assert isinstance(sent, dict)
    assert sent["to"] == PARTICIPANT
    [message_id] = graph.message_ids
    for status in ("sent", "read", "delivered", "failed", "read"):
        whatsapp.status(message_id, status)
    whatsapp.status("wamid.never-ours", "read")
    relay_all(whatsapp.scene.server)
    assert sends(whatsapp.scene) == [("READ", None)]
    assert delivery_statuses(whatsapp.scene) == ["DELIVERED", "FAILED", "READ"]


def test_a_status_that_arrives_before_the_send_returns_waits_for_it(
    whatsapp: WhatsApp, secrets_dir: Path, graph: FakeGraph, graph_url: str
) -> None:
    def arrive(message_id: str) -> None:
        whatsapp.status(message_id, "delivered")
        relay_all(whatsapp.scene.server)
        assert delivery_statuses(whatsapp.scene) == []

    graph.during = arrive
    whatsapp.says("hello")
    dispatch(whatsapp.scene.server, secrets_dir, graph_url)
    assert sends(whatsapp.scene) == [("ACCEPTED", None)]
    waiting = (
        "SELECT o.last_error FROM transport.outbox o JOIN capture.events e USING (event_id)"
        " WHERE e.connection_id = %s AND e.kind = 'delivery_status' AND o.state = 'pending'"
    )
    with whatsapp.scene.evidence_db() as admin:
        connection_id = (whatsapp.scene.connection_id,)
        assert admin.execute(waiting, connection_id).fetchall() == [("SEND_NOT_FINISHED",)]
        admin.execute("UPDATE transport.outbox SET next_run_at = now() WHERE state = 'pending'")
    relay_all(whatsapp.scene.server)
    assert sends(whatsapp.scene) == [("DELIVERED", None)]


def test_a_closed_reply_window_blocks_the_send(
    whatsapp: WhatsApp, secrets_dir: Path, graph: FakeGraph, graph_url: str
) -> None:
    whatsapp.says("hello from yesterday", age=timedelta(hours=25))
    dispatch(whatsapp.scene.server, secrets_dir, graph_url)
    assert sends(whatsapp.scene) == [("CANCELED", "REPLY_WINDOW_CLOSED")]
    assert not graph.sent


def test_only_a_real_round_trip_marks_a_connection_live(
    whatsapp: WhatsApp,
    secrets_dir: Path,
    graph: FakeGraph,
    graph_url: str,
    migrated_server: PostgresServer,
) -> None:
    scene = whatsapp.scene
    with migrated_server.connect_as_superuser(Database.CASE) as admin:
        with pytest.raises(AdminError, match="NO_ROUND_TRIP"):
            record_round_trip(admin, scene.connection_id, None)
        whatsapp.says("hello")
        with pytest.raises(AdminError, match="NO_ROUND_TRIP"):
            record_round_trip(admin, scene.connection_id, None)
        dispatch(migrated_server, secrets_dir, graph_url)
        assert not live(scene)  # Neither a message nor an accepted reply marks it by itself.

        # The command asks a stand-in here, so it must refuse.
        settings = environment(
            migrated_server,
            POSTGRES_PASSWORD=migrated_server.superuser_password,
            CYBERTRACE_GRAPH_API_URL=graph_url,
            CYBERTRACE_SECRETS_DIR=str(secrets_dir),
        )
        command = [
            sys.executable,
            "-m",
            "cybertrace.admin",
            "verify-live",
            str(scene.connection_id),
        ]
        refused = subprocess.run(command, env=settings, capture_output=True, text=True, timeout=60)
        assert refused.returncode == 1
        assert "NOT_OFFICIAL_ADDRESS" in refused.stderr
        assert not live(scene)

        record_round_trip(admin, scene.connection_id, None)
    assert live(scene)
    with scene.case_db() as admin:
        [(inbound, outbound)] = admin.execute(
            "SELECT inbound_event_id, outbound_event_id FROM channel.verification_runs"
            " WHERE connection_id = %s AND result = 'pass'",
            (scene.connection_id,),
        ).fetchall()
    assert inbound
    assert outbound


def test_an_echo_of_our_own_message_makes_no_turn(
    capture_url: str, migrated_server: PostgresServer
) -> None:
    scene = add_scene(migrated_server, "messenger", "webhook")
    with scene.case_db() as admin:
        [(page,)] = admin.execute(
            "SELECT account_ref FROM channel.connections WHERE connection_id = %s",
            (scene.connection_id,),
        ).fetchall()
    echo = page_message(page, scene.thread_ref, is_echo=True)
    entry: JsonValue = {"id": page, "messaging": [echo]}
    body = json.dumps({"object": "page", "entry": [entry]}).encode()
    headers = {"x-hub-signature-256": sign(body, SecretStr(WEBHOOK_SECRET))}
    answer = httpx.post(f"{capture_url}/hooks/{scene.connection_id}", content=body, headers=headers)
    assert answer.status_code == 200
    assert count(scene, "events") == 0
    assert count(scene, "rejections") == 1
