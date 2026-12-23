"""The browser process: it takes visits from the dispatcher and from nobody else."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from playwright.async_api import Browser, Playwright, async_playwright
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from cybertrace.agents.team import build_team
from cybertrace.browser.visit import visit
from cybertrace.connectors.base import same
from cybertrace.core.bodies import BodyTooLargeError, read_body
from cybertrace.core.browser import VisitRequest
from cybertrace.core.config import BrowserSettings
from cybertrace.gateway.client import Completer, GatewayClient

MAX_REQUEST_BYTES = 100_000
# Without this, a page could reach other addresses over WebRTC, which the proxy cannot see.
LAUNCH_ARGUMENTS = ["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"]


class Chromium:
    """One browser, started again if it has died. Each visit has a profile of its own in it."""

    def __init__(self, settings: BrowserSettings, playwright: Playwright) -> None:
        self.settings = settings
        self.playwright = playwright
        self.browser: Browser | None = None
        self.starting = asyncio.Lock()

    async def running(self) -> Browser:
        async with self.starting:
            if self.browser is None or not self.browser.is_connected():
                self.browser = await self.playwright.chromium.launch(
                    executable_path=self.settings.chromium_path,
                    headless=not self.settings.browser_headed,
                    args=LAUNCH_ARGUMENTS,
                )
            return self.browser


def create_app(settings: BrowserSettings, model: Completer | None = None) -> Starlette:
    """model is given only by tests. Otherwise the navigator asks the model gateway."""
    navigator = build_team(settings.agents).browser_navigator

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        async with async_playwright() as playwright, GatewayClient(settings.gateway_url) as gateway:
            app.state.chromium = Chromium(settings, playwright)
            app.state.model = model or gateway
            yield
            if app.state.chromium.browser:
                await app.state.chromium.browser.close()

    async def visits(request: Request) -> Response:
        secret = settings.browser_secret
        sent = request.headers.get("authorization", "")
        if secret is None or not same(f"Bearer {secret.get_secret_value()}", sent):
            return JSONResponse({"reason": "NOT_ALLOWED"}, 401)
        try:
            wanted = VisitRequest.model_validate_json(await read_body(request, MAX_REQUEST_BYTES))
        except (ValidationError, BodyTooLargeError):
            return JSONResponse({"reason": "BAD_REQUEST"}, 422)
        browser = await request.app.state.chromium.running()
        found = await visit(browser, wanted, navigator, request.app.state.model)
        return Response(found.model_dump_json(round_trip=True), media_type="application/json")

    return Starlette(routes=[Route("/visits", visits, methods=["POST"])], lifespan=lifespan)
