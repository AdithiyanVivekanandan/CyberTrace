"""Two small demo shops that we own, built differently: an enquiry form and a chat widget.

Each has a changed layout, a page behind a check for people and a page behind a login, to show
that the browser adapts to the first and stops at the others. Nothing is sold and nothing is real.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from html import escape
from urllib.parse import parse_qs

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

FORM_REPLY = "Our sales desk will call you. To confirm, message us on 98765 43210."
CHAT_REPLY = "Yes, it is in stock. Pay the booking amount to ravi@okaxis."


@dataclass
class Shop:
    """What the shop received, so that a demonstration can be checked."""

    changed: bool = False
    delay_s: float = 0  # How long an answer to an enquiry takes.
    enquiries: list[str] = field(default_factory=list)

    async def take(self, message: str) -> None:
        self.enquiries.append(message)
        await asyncio.sleep(self.delay_s)


def page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(
        f"<!doctype html><html lang=en><head><meta charset=utf-8><title>{title}</title></head>"
        f"<body><p>Demo shop. Nothing here is real.</p>{body}</body></html>"
    )


ENQUIRY_PLAIN = """<h1>Contact the seller</h1>
<form method=post action=/enquiries>
  <p><label for=n>Your name (optional)</label> <input id=n name=name></p>
  <p><label for=m>Your message</label><br><textarea id=m name=message rows=5></textarea></p>
  <button type=submit>Send enquiry</button>
</form>"""
ENQUIRY_CHANGED = """<header><form action=/><input name=search placeholder="Search products">
<input type=submit value=Go></form></header>
<table><tr><td><h2>Questions about this item?</h2></td></tr>
<tr><td><form method=post action=/enquiries>
  <textarea name=message placeholder="Type your question here"></textarea>
  <div><input type=submit value="Ask the seller"></div>
</form></td></tr></table>
<footer><input type=email placeholder="Email for offers"></footer>"""
CHALLENGE = """<h1>One more step</h1>
<div class=g-recaptcha><label><input type=checkbox> I'm not a robot</label></div>"""
LOGIN = """<h1>Members only</h1>
<form method=post action=/session><input name=user placeholder="User name">
<input type=password name=password placeholder=Password><button>Log in</button></form>"""


def form_shop(shop: Shop) -> Starlette:
    """The shop with an enquiry form that loads a new page."""

    async def contact(request: Request) -> Response:
        return page("Teak Home: contact", ENQUIRY_CHANGED if shop.changed else ENQUIRY_PLAIN)

    async def enquiries(request: Request) -> Response:
        fields = parse_qs((await request.body()).decode())
        await shop.take(fields.get("message", [""])[0])
        return page("Teak Home: thank you", f"<h1>Thank you</h1><p>{escape(FORM_REPLY)}</p>")

    return shop_app(contact, [Route("/enquiries", enquiries, methods=["POST"])])


# What the page's script does: show the widget, send over fetch and add both lines to the log.
WIDGET_SCRIPT = """
const log = document.getElementById('log');
const box = document.getElementById('box');
function line(text) { const p = document.createElement('p'); p.textContent = text; log.append(p); }
document.getElementById('go').addEventListener('click', async () => {
  const text = box.value === undefined ? box.innerText : box.value;
  if (!text.trim()) return;
  line('You: ' + text);
  if (box.value === undefined) box.innerText = ''; else box.value = '';
  const answer = await fetch('/api/messages', {method: 'POST', body: JSON.stringify({text})});
  line('Seller: ' + (await answer.json()).reply);
});
"""
CHAT_PLAIN = f"""<h1>Gadget Corner</h1><p>Phones and accessories.</p>
<button onclick="document.getElementById('chat').hidden = false">Chat with us</button>
<div id=chat hidden>
  <div id=log></div>
  <input id=box placeholder="Type a message"> <button id=go>Send</button>
</div>
<script>{WIDGET_SCRIPT}</script>"""
CHAT_CHANGED = """<nav><a href=#about>About us</a></nav>
<section id=about><h2>Gadget Corner</h2></section>
<aside><button onclick="document.getElementById('frame').hidden = false">Ask the seller</button>
<iframe id=frame src=/widget hidden width=420 height=320 title=support></iframe></aside>"""
WIDGET = f"""<div id=log></div>
<div id=box contenteditable=true aria-label="Write your question"
     style="border:1px solid;min-height:2em"></div>
<button id=go aria-label="Send message">&#10148;</button>
<script>{WIDGET_SCRIPT}</script>"""


def chat_shop(shop: Shop) -> Starlette:
    """The shop with a chat widget that stays on the same page."""

    async def home(request: Request) -> Response:
        return page("Gadget Corner", CHAT_CHANGED if shop.changed else CHAT_PLAIN)

    async def widget(request: Request) -> Response:
        return HTMLResponse(f"<!doctype html><meta charset=utf-8><body>{WIDGET}</body>")

    async def messages(request: Request) -> Response:
        await shop.take(str((await request.json())["text"]))
        return JSONResponse({"reply": CHAT_REPLY})

    return shop_app(
        home, [Route("/widget", widget), Route("/api/messages", messages, methods=["POST"])]
    )


def shop_app(front: Callable[[Request], Awaitable[Response]], routes: list[Route]) -> Starlette:
    async def challenge(request: Request) -> Response:
        return page("Checking", CHALLENGE)

    async def login(request: Request) -> Response:
        return page("Log in", LOGIN)

    return Starlette(
        routes=[
            Route("/", front),
            Route("/contact", front),
            Route("/captcha", challenge),
            Route("/login", login),
            *routes,
        ]
    )
