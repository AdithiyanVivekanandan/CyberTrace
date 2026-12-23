"""The two demo shops, a site that is not allowed, and a real browser process."""

import asyncio
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr
from starlette.applications import Starlette

from cybertrace.browser.app import create_app
from cybertrace.core.browser import BrowserClient, Visit, VisitRequest
from cybertrace.core.config import BrowserSettings
from cybertrace.gateway.schemas import CaseRules
from cybertrace.shops.app import Shop, chat_shop, form_shop
from tests.integration.api.conftest import api, api_app, api_url
from tests.integration.worker.harness import ScriptedModel
from tests.serving import serve

__all__ = ["api", "api_app", "api_url"]  # The API fixtures, for the tests that send through it.
SECRET = "test-browser-secret"  # noqa: S105 - a fake secret
MESSAGE = 'Is the teak table still available? Price & delivery, "please" 😀'
RULES = CaseRules(workspace="live", external_ai_allowed=False)
KINDS = {"form": (form_shop, "/contact"), "chat": (chat_shop, "/contact")}


@dataclass
class WatchedShop(Shop):
    received: threading.Event = field(default_factory=threading.Event)

    async def take(self, message: str) -> None:
        self.received.set()
        await super().take(message)


@dataclass(frozen=True)
class Served:
    shop: WatchedShop
    origin: str
    page: str


Open = Callable[..., Served]


@pytest.fixture
def open_shop() -> Iterator[Open]:
    """open_shop("form", changed=True) serves a new shop until the test ends."""
    running = []

    def start(kind: str, **settings: object) -> Served:
        build, path = KINDS[kind]
        shop = WatchedShop(**settings)  # type: ignore[arg-type]
        context = serve(build(shop))
        origin = context.__enter__()
        running.append(context)
        return Served(shop, origin, origin + path)

    yield start
    for context in running:
        context.__exit__(None, None, None)


@pytest.fixture
def serve_site() -> Iterator[Callable[[Starlette], str]]:
    running = []

    def start(app: Starlette) -> str:
        context = serve(app)
        running.append(context)
        return context.__enter__()

    yield start
    for context in running:
        context.__exit__(None, None, None)


@pytest.fixture(scope="session")
def browser_url() -> Iterator[str]:
    settings = BrowserSettings(browser_secret=SecretStr(SECRET))
    with serve(create_app(settings, ScriptedModel())) as url:
        yield url


def ask(browser_url: str, origin: str, page: str, message: str = MESSAGE) -> Visit:
    async def run() -> Visit:
        async with httpx.AsyncClient() as http:
            client = BrowserClient(http, browser_url, SecretStr(SECRET))
            request = VisitRequest(
                dispatch_id=uuid4(),
                origin=origin,
                url=page,
                message=message,
                rules=RULES,
            )
            return await client.visit(request)

    return asyncio.run(run())
