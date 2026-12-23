"""A platform that does what a test tells it to, and helpers to run the dispatcher."""

from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from cybertrace.connectors.base import SendResult
from cybertrace.connectors.registry import ApiUrls, Connectors
from cybertrace.core.http import create_http_client
from cybertrace.core.secrets import SecretStore
from cybertrace.db.logins import Database
from cybertrace.dispatcher.service import LEASE, SEND_TIMEOUT_S, Dispatcher
from tests.conftest import PostgresServer
from tests.integration.evidence import relay_all, with_engines
from tests.integration.scene import Scene
from tests.integration.worker.harness import (
    ScriptedModel,
    approved_scene,
    drain,
    forget_jobs,
    real_steps,
    reply,
    rows,
    say,
)

Behaviour = Callable[[], Awaitable[SendResult]]


async def accept() -> SendResult:
    return SendResult("accepted", b"{}", f"ref-{uuid4()}", 200)


class FakePlatform:
    """Remembers every message it was asked to send."""

    reply_window: timedelta | None = None

    def __init__(self, behaviour: Behaviour = accept) -> None:
        self.behaviour = behaviour
        self.sent: list[str] = []

    async def send(self, thread_ref: str, text: str, timeout_s: float) -> SendResult:
        self.sent.append(text)
        return await self.behaviour()


class FakeConnectors(Connectors):
    def __init__(self, platform: FakePlatform) -> None:
        super().__init__(create_http_client(), SecretStore(Path("/nonexistent")), ApiUrls())
        self.platform = platform

    def open(  # type: ignore[override]
        self, provider: str, secret_ref: str | None, account_ref: str
    ) -> FakePlatform:
        return self.platform


def dispatcher_of(
    engines: Mapping,  # type: ignore[type-arg]
    platform: FakePlatform,
    lease: timedelta = LEASE,
    send_timeout_s: float = SEND_TIMEOUT_S,
) -> Dispatcher:
    return Dispatcher(engines, FakeConnectors(platform), lease, send_timeout_s)


def dispatch(server: PostgresServer, platform: FakePlatform) -> int:
    async def work(engines: Mapping) -> int:  # type: ignore[type-arg]
        return await dispatcher_of(engines, platform).run_once()

    return with_engines(server, "dispatcher", work)


def forget_sends(server: PostgresServer) -> None:
    """Other tests leave work behind. A worker or dispatcher here would take it up."""
    relay_all(server)
    forget_jobs(server)
    with server.connect_as_superuser(Database.CASE) as admin:
        admin.execute(
            "UPDATE chat.dispatches SET status = 'CANCELED' WHERE status IN ('QUEUED', 'PREPARED')"
        )
        admin.execute("UPDATE chat.proposals SET status = 'STALE' WHERE status = 'ALLOWED'")


def propose(server: PostgresServer, scene: Scene, message: str, draft: str = "Go on.") -> None:
    """The participant writes, and the worker proposes a reply in the real way."""
    say(server, scene, message)
    drain(server, real_steps(ScriptedModel(reply("draft", draft))))


def proposed_scene(server: PostgresServer, draft: str = "Go on.") -> Scene:
    scene = approved_scene(server)
    propose(server, scene, "hello", draft)
    return scene


def sends(scene: Scene) -> list[tuple]:  # type: ignore[type-arg]
    return rows(
        scene,
        "SELECT status, reconcile_note FROM chat.dispatches WHERE case_id = %s ORDER BY created_at",
    )


def proposals(scene: Scene) -> list[str]:
    query = "SELECT status FROM chat.proposals WHERE case_id = %s ORDER BY created_at"
    return [row[0] for row in rows(scene, query)]


def held(scene: Scene) -> bool:
    query = "SELECT bool_or(automation_hold) FROM chat.threads WHERE case_id = %s"
    return bool(rows(scene, query)[0][0])


def attempts(scene: Scene) -> list[tuple]:  # type: ignore[type-arg]
    return rows(
        scene,
        "SELECT outcome, error_code, result_event_id IS NOT NULL FROM chat.dispatch_attempts"
        " WHERE case_id = %s ORDER BY started_at",
    )


def change(scene: Scene, statement: str) -> None:
    """Change the scene's case directly, with its case ID as the only parameter."""
    with scene.case_db() as admin:
        admin.execute(statement.encode(), (scene.case_id,))
