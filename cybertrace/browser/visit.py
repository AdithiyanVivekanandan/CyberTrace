"""One visit: open the page, let the navigator pick controls, send the message once, and look.

Nothing is submitted twice. Once the send control is pressed, no further action is taken. The
visit is accepted only if the site was seen to take a request that carried the message, and failed
only if nothing left the browser. Everything between is unknown.
"""

import asyncio
import json
import logging
from collections import Counter
from urllib.parse import unquote_plus

from cybertrace_contracts.agents import NavigatorRequest, NavigatorResult
from playwright.async_api import Browser, BrowserContext, Error, Page, Request, WebSocket

from cybertrace.agents.port import Agent
from cybertrace.browser.page import Control, controls, stop_reason, visible_text
from cybertrace.browser.proxy import AllowProxy
from cybertrace.core.browser import (
    VISIT_TIMEOUT_S,
    Action,
    Outcome,
    Snapshot,
    Visit,
    VisitRequest,
    encoded,
    origin_of,
)
from cybertrace.core.logging import LogEvent
from cybertrace.gateway.client import Completer

logger = logging.getLogger(__name__)
OBJECTIVE = "Send the message to the seller through this page, once."
MAX_ACTIONS = 8
PAGE_TIMEOUT_MS = 20_000
REPLY_WAIT_S = 10.0
STILL_S = 1.5  # The page counts as finished when its text has not changed for this long.
MAX_HTML = 2_000_000
MAX_REPLY = 20_000
Navigator = Agent[NavigatorRequest, NavigatorResult]


class BrowserEvent(LogEvent):
    VISIT_FAILED = "browser.visit_failed"


class Session:
    def __init__(
        self, request: VisitRequest, navigator: Navigator, model: Completer, proxy: AllowProxy
    ) -> None:
        self.request = request
        self.navigator = navigator
        self.model = model
        self.proxy = proxy
        self.submitted = False
        self.filled: set[str] = set()
        self.tried: set[str] = set()
        self.actions: list[Action] = []
        self.snapshots: list[Snapshot] = []
        self.sends: list[Request] = []  # Requests that carried something away after the submit.
        self.frames: list[bool] = []  # Websocket frames sent after it: did each carry the message?

    async def run(self, context: BrowserContext) -> Visit:
        context.set_default_timeout(PAGE_TIMEOUT_MS)
        # On the context, so that popups and frames are watched too.
        context.on("request", self.note_request)
        context.on("page", lambda opened: opened.on("websocket", self.note_websocket))
        page = await context.new_page()
        try:
            answer = await page.goto(self.request.url, wait_until="domcontentloaded")
            if answer and origin_of(answer.url) != origin_of(self.request.origin):
                return await self.stop(page, "BLOCKED_ADDRESS")
            if answer and answer.status >= 400:
                reason = "LOGIN_REQUIRED" if answer.status == 401 else "REFUSED_BY_SITE"
                return await self.stop(page, "BLOCKED_ADDRESS" if self.proxy.blocked else reason)
            return await self.navigate(page)
        except (Error, TimeoutError):
            logger.exception(
                BrowserEvent.VISIT_FAILED, extra={"dispatch_id": self.request.dispatch_id}
            )
            return self.lost()

    async def navigate(self, page: Page) -> Visit:
        for _ in range(MAX_ACTIONS):
            await page.wait_for_load_state("domcontentloaded")
            if reason := await stop_reason(page):
                return await self.stop(page, reason)
            found = await controls(page, self.filled, self.tried)
            choice = await self.ask(found)
            if choice is None:
                return await self.stop(page, "NAVIGATOR_ERROR")
            control = next((c for c in found if c.element.ref == choice.element_ref), None)
            label = control.element.label if control else ""
            self.actions.append(
                Action(action=choice.action, label=label, reason_code=choice.reason_code)
            )
            if control is None:
                if choice.action != "wait":
                    return await self.stop(page, choice.reason_code)
                await asyncio.sleep(1)
            elif choice.action == "fill":
                if not await self.fill(control):
                    return await self.stop(page, "MESSAGE_DOES_NOT_FIT")
            elif self.filled:
                return await self.submit(page, control)  # Any press now may send the message.
            elif choice.action == "click":
                self.tried.add(label)
                await control.handle.click()
            else:
                return await self.stop(page, "NOTHING_FILLED")
        return await self.stop(page, "TOO_MANY_STEPS")

    async def ask(self, found: list[Control]) -> NavigatorResult | None:
        rules = self.request.rules
        request = NavigatorRequest(
            schema_version="1",
            environment="simulated" if rules.workspace == "simulation" else "authorized_test",
            objective=OBJECTIVE,
            message=self.request.message,
            elements=[control.element for control in found],
        )
        try:
            return (await self.navigator.run(request, self.model, rules)).result
        except Exception:  # A teammate's agent may raise anything.
            logger.exception(
                BrowserEvent.VISIT_FAILED, extra={"dispatch_id": self.request.dispatch_id}
            )
            return None

    async def fill(self, control: Control) -> bool:
        """False if the field would not hold the whole approved text."""
        if control.element.role != "text_input":
            return False
        await control.handle.fill(self.request.message)
        held = await control.handle.evaluate("e => e.value === undefined ? e.innerText : e.value")
        if held.strip() != self.request.message.strip().replace("\r\n", "\n"):
            return False
        self.filled.add(control.element.label)
        return True

    async def submit(self, page: Page, control: Control) -> Visit:
        before = await visible_text(page)
        await self.keep(page)
        self.submitted = True
        await control.handle.click()
        await self.something_left()
        outcome, reason = await self.judge()
        after = await settled_text(page)
        await self.keep(page)
        if interrupted := await stop_reason(page):
            outcome, reason = "unknown", f"{interrupted}_AFTER_SUBMIT"
        reply = new_lines(before, after, self.request.message) if outcome == "accepted" else ""
        return self.result(outcome, reason, reply or None)

    async def something_left(self) -> None:
        """A page may send a moment after the press. Waiting here, nothing late is called unsent."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + REPLY_WAIT_S
        while loop.time() < deadline and not (self.sends or self.frames):
            await asyncio.sleep(0.1)

    async def judge(self) -> tuple[Outcome, str | None]:
        """What the site did with what left the browser."""
        allowed = origin_of(self.request.origin)
        own = [request for request in self.sends if origin_of(request.url) == allowed]
        carrying = [request for request in own if self.carries(sent_data(request))]
        if carrying:
            try:
                async with asyncio.timeout(PAGE_TIMEOUT_MS / 1000):
                    response = await carrying[-1].response()
            except TimeoutError:
                response = None
            if response is None or response.status >= 500:
                return "unknown", "NO_ANSWER"
            if response.status >= 400:
                return "failed", "REFUSED_BY_SITE"
            return "accepted", None
        if any(self.frames):
            return "accepted", None
        if own or self.frames:
            return "unknown", "NOT_CONFIRMED"
        return "failed", "BLOCKED_ADDRESS" if self.sends else "NOT_SUBMITTED"

    def carries(self, data: str) -> bool:
        """Whether the message is in the data, plain or as a form or JSON writes it."""
        message = self.request.message.strip().replace("\r\n", "\n")
        data = data.replace("\r\n", "\n")
        written = (json.dumps(message)[1:-1], json.dumps(message, ensure_ascii=False)[1:-1])
        return any(
            form in text for text in (data, unquote_plus(data)) for form in (message, *written)
        )

    def note_request(self, request: Request) -> None:
        """A form sent by GET carries the message in its address."""
        if not self.submitted:
            return
        if request.method not in ("GET", "HEAD", "OPTIONS") or self.carries(request.url):
            self.sends.append(request)

    def note_websocket(self, socket: WebSocket) -> None:
        def sent(payload: str | bytes) -> None:
            if self.submitted:
                text = payload if isinstance(payload, str) else payload.decode(errors="replace")
                self.frames.append(self.carries(text))

        socket.on("framesent", sent)

    async def keep(self, page: Page) -> None:
        """A snapshot for the evidence store."""
        self.snapshots.append(
            Snapshot(
                url=page.url,
                text=await visible_text(page),
                html=(await page.content())[:MAX_HTML],
                screenshot=encoded(await page.screenshot()),
            )
        )

    async def stop(self, page: Page, reason: str) -> Visit:
        """Nothing was submitted. Show what the browser saw."""
        await self.keep(page)
        return self.result("failed", reason, None)

    def lost(self) -> Visit:
        if self.submitted:
            return self.result("unknown", "BROWSER_LOST", None)
        return self.result("failed", "PAGE_ERROR", None)

    def result(self, outcome: Outcome, reason: str | None, reply: str | None) -> Visit:
        return Visit(
            outcome=outcome,
            reason=reason,
            reply=reply,
            actions=self.actions,
            snapshots=self.snapshots,
            blocked=self.proxy.blocked[:100],
        )


async def settled_text(page: Page) -> str:
    """The page's text once it has stopped changing, or after the longest wait for a reply."""
    loop = asyncio.get_running_loop()
    deadline, changed, last = loop.time() + REPLY_WAIT_S, loop.time(), ""
    while loop.time() < deadline:
        await asyncio.sleep(0.25)
        try:
            text = await visible_text(page)
        except Error:
            if page.is_closed():
                raise
            continue  # The page is loading its next address.
        if text != last:
            changed, last = loop.time(), text
        elif loop.time() - changed >= STILL_S:
            break
    return last


def sent_data(request: Request) -> str:
    """The address and the body of a request, as text."""
    body = request.post_data_buffer or b""
    return f"{request.url}\n{body.decode(errors='replace')}"


def new_lines(before: str, after: str, message: str) -> str:
    """What appeared on the page after the send, apart from our own words."""
    ours = {line.strip() for line in message.splitlines()} | {message.strip()}
    seen = Counter(line.strip() for line in before.splitlines())
    fresh = []
    for line in (line.strip() for line in after.splitlines()):
        if seen[line]:
            seen[line] -= 1
        elif line and line not in ours and message.strip() not in line:
            fresh.append(line)
    return "\n".join(fresh)[:MAX_REPLY]


async def visit(
    browser: Browser, request: VisitRequest, navigator: Navigator, model: Completer
) -> Visit:
    """A fresh profile each time, and no way out except to the request's origin."""
    if origin_of(request.url) != origin_of(request.origin) or origin_of(request.url) is None:
        return Visit(outcome="failed", reason="WRONG_ORIGIN")
    proxy = AllowProxy(request.origin)
    async with proxy.listen() as address:
        session = Session(request, navigator, model, proxy)
        context = None
        try:
            async with asyncio.timeout(VISIT_TIMEOUT_S):
                context = await browser.new_context(
                    proxy={"server": address, "bypass": "<-loopback>"},
                    service_workers="block",
                    accept_downloads=False,
                )
                return await session.run(context)
        except (Error, TimeoutError):
            logger.exception(BrowserEvent.VISIT_FAILED, extra={"dispatch_id": request.dispatch_id})
            return session.lost()
        finally:
            if context:
                try:
                    await context.close()
                except Error:
                    logger.exception(
                        BrowserEvent.VISIT_FAILED, extra={"dispatch_id": request.dispatch_id}
                    )
