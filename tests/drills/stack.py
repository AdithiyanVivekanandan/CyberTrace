"""The whole backend as real processes on a throwaway PostgreSQL, driven from outside.

The demonstrations, the failure drills and the soak run all use this. Nothing here reaches the
internet: the platforms and, unless asked otherwise, the model are simulated.
"""

import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from pydantic import SecretStr

from cybertrace.connectors.base import sign
from cybertrace.connectors.simulated import SIGNATURE_HEADER
from cybertrace.connectors.telegram import SECRET_HEADER
from cybertrace.db.logins import Database
from cybertrace.db.migrate import migrate
from cybertrace.shops.app import Shop, chat_shop, form_shop
from tests.conftest import PostgresServer, docker, wait_until_ready
from tests.drills.fakes import FakeTelegram, model_app, telegram
from tests.integration.api.conftest import ORIGIN, PASSWORD, Api
from tests.integration.api.test_process import run_admin
from tests.integration.api.world import send
from tests.processes import environment
from tests.serving import serve

# The order of starting. The dispatcher is last, and first to stop.
PROCESSES = (
    "seal",
    "relay",
    "gateway",
    "intake",
    "api",
    "worker",
    "reconciler",
    "capture",
    "browser",
    "dispatcher",
)
MODULES = {"intake": "cybertrace.capture.intake"}
LISTENING = ("gateway", "intake", "api", "capture", "browser")
WEBHOOK_SECRET = "simulated-webhook-secret"  # noqa: S105 - for the simulated platform only


def say(line: str) -> None:
    sys.stdout.write(f"{line}\n")
    sys.stdout.flush()


def free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        return int(listener.getsockname()[1])


def wait_for(condition: Callable[[], object], what: str, seconds: float = 90) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"never happened: {what}")
        time.sleep(0.2)


@contextmanager
def postgres(disk: str | None) -> Iterator[PostgresServer]:
    """disk: a size limit, for a data folder held in memory. Without it, data survives restarts."""
    password, port = secrets.token_urlsafe(24), free_port()
    storage = [f"--tmpfs=/var/lib/postgresql/data:size={disk}"] if disk else []
    container = docker(
        "run",
        "--detach",
        "--label=cybertrace.purpose=drill",
        f"--publish=127.0.0.1:{port}:5432",
        *storage,
        "--env=POSTGRES_PASSWORD",
        "--env=POSTGRES_INITDB_ARGS=--encoding=UTF8 --locale=C.UTF-8",
        "postgres:16",
        "postgres",
        *(["-cmax_wal_size=64MB", "-cmin_wal_size=32MB"] if disk else []),
        env={**os.environ, "POSTGRES_PASSWORD": password},
    )
    try:
        server = PostgresServer(port, password, container)
        wait_until_ready(server)
        migrate(server.settings())
        yield server
    finally:
        docker("rm", "--force", "--volumes", container)


@dataclass
class Stack:
    server: PostgresServer
    folder: Path
    settings: dict[str, str]
    urls: dict[str, str]
    telegram: FakeTelegram
    shops: list[str]
    running: dict[str, subprocess.Popen[bytes]] = field(default_factory=dict)

    def start(self, name: str) -> None:
        log = (self.folder / f"{name}.log").open("ab")
        command = [sys.executable, "-m", MODULES.get(name, f"cybertrace.{name}")]
        self.running[name] = subprocess.Popen(command, env=self.settings, stdout=log, stderr=log)
        log.close()
        if name in LISTENING:
            port = int(self.urls[name].rsplit(":", 1)[1])

            def answering() -> bool:
                assert self.running[name].poll() is None, f"{name} stopped:\n{self.log(name)}"
                with socket.socket() as probe:
                    return probe.connect_ex(("127.0.0.1", port)) == 0

            wait_for(answering, f"{name} listens")

    def kill(self, name: str) -> None:
        """As a crash does it: no chance to finish anything."""
        process = self.running.pop(name)
        process.kill()
        process.wait()

    def log(self, name: str) -> str:
        return (self.folder / f"{name}.log").read_text(errors="replace")[-3_000:]

    def check_alive(self) -> None:
        for name, process in self.running.items():
            assert process.poll() is None, f"{name} stopped:\n{self.log(name)}"

    def count(self, query: str, database: Database = Database.CASE) -> int:
        with self.server.connect_as_superuser(database) as admin:
            row = admin.execute(query.encode()).fetchone()
        assert row is not None
        return int(row[0])


@contextmanager
def stack(model_url: str | None = None, disk: str | None = None) -> Iterator[Stack]:
    """model_url: a real model server, like http://127.0.0.1:11434/v1. Without it, simulated."""
    with (
        postgres(disk) as server,
        tempfile.TemporaryDirectory() as temporary,
        telegram() as platform,
        serve(model_app()) as model,
        serve(form_shop(Shop())) as first_shop,
        serve(chat_shop(Shop())) as second_shop,
    ):
        folder = Path(temporary)
        (folder / "checkpoint").mkdir()
        for name in ("sim_bot_webhook", "tg_bot_webhook", "tg_bot_token"):
            (folder / name).write_text(
                WEBHOOK_SECRET if name.endswith("webhook") else "1:simulated"
            )
        ports = {name: free_port() for name in LISTENING}
        urls = {name: f"http://127.0.0.1:{port}" for name, port in ports.items()}
        settings = environment(
            server,
            CYBERTRACE_ALLOWED_ORIGINS=ORIGIN,
            CYBERTRACE_SECRETS_DIR=str(folder),
            CYBERTRACE_CHECKPOINT_DIR=str(folder / "checkpoint"),
            CYBERTRACE_MODEL_URL=model_url or f"{model}/v1",
            CYBERTRACE_GATEWAY_URL=urls["gateway"],
            CYBERTRACE_INTAKE_URL=urls["intake"],
            CYBERTRACE_BROWSER_URL=urls["browser"],
            CYBERTRACE_INTAKE_SECRET=secrets.token_hex(32),
            CYBERTRACE_BROWSER_SECRET=secrets.token_hex(32),
            CYBERTRACE_TELEGRAM_API_URL=platform.url,
            CYBERTRACE_WORKER_LEASE_SECONDS="6",
            HOME=os.environ["HOME"],  # Where Playwright keeps its browser.
            **{f"CYBERTRACE_{name.upper()}_PORT": str(port) for name, port in ports.items()},
        )
        made = Stack(server, folder, settings, urls, platform, [first_shop, second_shop])
        try:
            for name in PROCESSES:
                made.start(name)
            yield made
        finally:
            for name in reversed(list(made.running)):
                made.kill(name)


@dataclass
class Chat:
    """One conversation of a case: a connection, an engagement and its thread."""

    provider: str
    connection_id: str
    engagement_id: str
    thread_ref: str


@dataclass
class Investigator:
    """A supervisor who leads every case that they make, using only the public API."""

    stack: Stack
    api: Api
    token: str

    def call(self, method: str, path: str, body: Any = None, status: int | None = None) -> Any:  # noqa: ANN401 - JSON
        response = send(self.api, self.token, method, path, body)
        expected = status or (200 if method == "GET" else 201)
        assert response.status_code == expected, f"{method} {path}: {response.text}"
        return response.json() if response.content else None

    def items(self, path: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = self.call("GET", path)["items"]
        return found

    def case(self, workspace: str = "simulation") -> str:
        reference = f"DEMO-{uuid4().hex[:8]}"
        body = {"case_ref": reference, "title": "Simulated complaint", "workspace": workspace}
        return f"/v1/cases/{self.call('POST', '/v1/cases', body)['case_id']}"

    def chat(
        self,
        case: str,
        thread_ref: str,
        provider: str = "simulated",
        account_ref: str | None = None,
        actions: tuple[str, ...] = ("ask_questions",),
    ) -> Chat:
        """A connection, a consenting participant, an approved engagement and its route."""
        secret = {"simulated": "sim_bot", "telegram": "tg_bot"}.get(provider)
        connection = self.call(
            "POST",
            "/v1/connections",
            {
                "provider": provider,
                "label": provider,
                "account_ref": account_ref or uuid4().hex,
                "receive_mode": "browser" if provider == "website" else "webhook",
                "secret_ref": secret,
            },
        )["connection_id"]
        participant = self.call(
            "POST",
            f"{case}/participants",
            {"label": "Tester", "consent_ref": "FORM-1", "consent_at": "2026-12-01T00:00:00Z"},
        )["participant_id"]
        engagement = self.call(
            "POST",
            f"{case}/engagements",
            {
                "participant_id": participant,
                "connection_id": connection,
                "objective": "Learn who is offering the job and how they want to be paid",
                "reply_allowed": True,
                "allowed_actions": list(actions),
                "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
            },
        )["engagement_id"]
        path = f"{case}/engagements/{engagement}"
        self.call("POST", f"{path}/commands", {"command": "approve", "expected_epoch": 1}, 200)
        self.call("POST", f"{path}/routes", {"provider_thread_ref": thread_ref})
        return Chat(provider, connection, engagement, thread_ref)

    def inbound(self, chat: Chat, text: str, number: int | None = None) -> int:
        """Deliver a message as the platform would. The same number is the same message."""
        number = number or int.from_bytes(secrets.token_bytes(5))
        now = datetime.now(UTC)
        if chat.provider == "telegram":
            update = {
                "update_id": number,
                "message": {
                    "message_id": number,
                    "date": int(now.timestamp()),
                    "chat": {"id": int(chat.thread_ref), "type": "private"},
                    "text": text,
                },
            }
            body = json.dumps(update).encode()
            headers = {SECRET_HEADER: WEBHOOK_SECRET}
        else:
            element = {
                "kind": "message_received",
                "event_id": str(number),
                "thread_ref": chat.thread_ref,
                "message_ref": str(number),
                "text": text,
                # The same number must give the same bytes, as a redelivery does.
                "sent_at": "2026-12-01T00:00:00Z",
            }
            body = json.dumps({"elements": [element]}).encode()
            headers = {SIGNATURE_HEADER: sign(body, SecretStr(WEBHOOK_SECRET))}
        url = f"{self.stack.urls['capture']}/hooks/{chat.connection_id}"
        return httpx.post(url, content=body, headers=headers, timeout=30).status_code

    def drafts(self, case: str) -> list[dict[str, Any]]:
        return self.items(f"{case}/proposals?status=NEEDS_REVIEW")

    def approve_draft(self, case: str) -> str:
        """Wait for a held reply and allow it. Returns its text."""
        try:
            wait_for(lambda: self.drafts(case), "a reply waits for review")
        except AssertionError as error:
            decided = [
                (p["action"], p["status"], p["reasons"], p["draft_text"])
                for p in self.items(f"{case}/proposals")
            ]
            raise AssertionError(f"{error}. The agent decided: {decided}") from error
        draft = self.drafts(case)[-1]
        self.call(
            "POST",
            f"{case}/proposals/{draft['proposal_id']}/reviews",
            {
                "decision": "approve",
                "expected_epoch": 2,
                "draft_sha256": hashlib.sha256(draft["draft_text"].encode()).hexdigest(),
            },
        )
        return str(draft["draft_text"])


@contextmanager
def investigator(running: Stack) -> Iterator[Investigator]:
    """Made with the admin command, as on a real install."""
    tenant, email = f"Demo {uuid4().hex[:8]}", f"{uuid4().hex[:8]}@example.com"
    assert run_admin(running.server, "create-tenant", tenant)[0] == 0
    options = ["create-user", "--tenant", tenant, "--email", email, "--name", "Demo"]
    code, output = run_admin(
        running.server, *options, "--role", "supervisor", typed=[PASSWORD, PASSWORD]
    )
    assert code == 0, output
    api = Api(running.urls["api"], running.server)
    try:
        response = api.try_login(email)
        assert response.status_code == 204, response.text
        api.client.cookies.clear()
        token = response.headers["set-cookie"].split(";")[0].split("=", 1)[1]
        yield Investigator(running, api, token)
    finally:
        api.client.close()
