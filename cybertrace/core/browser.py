"""What the dispatcher asks of the browser process, and what it gets back."""

import base64
from dataclasses import dataclass
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from pydantic import Base64Bytes, BaseModel, Field, SecretStr

from cybertrace.core.config import BrowserAccess
from cybertrace.gateway.schemas import CaseRules

VISIT_TIMEOUT_S = 90.0  # The longest a whole visit may take.
DEFAULT_PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443}
Outcome = Literal["accepted", "failed", "unknown"]


def origin_of(url: str) -> tuple[str, str, int] | None:
    """Scheme, host and port. Websockets count as the web origin they belong to."""
    try:
        parts = urlsplit(url)
        port = parts.port or DEFAULT_PORTS.get(parts.scheme)
    except ValueError:
        return None
    if parts.scheme not in DEFAULT_PORTS or not parts.hostname or not port or parts.username:
        return None
    scheme = {"ws": "http", "wss": "https"}.get(parts.scheme, parts.scheme)
    return scheme, parts.hostname, port


class VisitRequest(BaseModel):
    """origin is the only place the page may talk to. message is the approved text."""

    dispatch_id: UUID
    origin: str
    url: str
    message: Annotated[str, Field(min_length=1, max_length=20_000)]
    rules: CaseRules


class Snapshot(BaseModel):
    """What the browser showed at one moment."""

    url: str
    text: str
    html: str
    screenshot: Base64Bytes


class Action(BaseModel):
    action: str
    label: str
    reason_code: str


class Visit(BaseModel):
    """accepted: the site took it. failed: it was not sent. unknown: it may have been."""

    outcome: Outcome
    reason: str | None = None
    actions: list[Action] = []
    snapshots: list[Snapshot] = []
    reply: str | None = None
    blocked: list[str] = []


def encoded(image: bytes) -> bytes:
    """Base64Bytes fields are given encoded and read decoded."""
    return base64.b64encode(image)


@dataclass(frozen=True)
class BrowserClient:
    http: httpx.AsyncClient
    url: str
    secret: SecretStr

    @classmethod
    def configured(cls, http: httpx.AsyncClient, access: BrowserAccess) -> Self | None:
        """Nothing if no secret is set: websites are then not visited."""
        if access.browser_secret is None:
            return None
        return cls(http, access.browser_url, access.browser_secret)

    async def visit(self, request: VisitRequest) -> Visit:
        """An unclear end is unknown: the message may already be on the site."""
        try:
            response = await self.http.post(
                f"{self.url}/visits",
                content=request.model_dump_json(),
                headers={"Authorization": f"Bearer {self.secret.get_secret_value()}"},
                timeout=VISIT_TIMEOUT_S + 5,
            )
        except (httpx.ConnectError, httpx.ConnectTimeout):
            return Visit(outcome="failed", reason="NO_BROWSER")
        except httpx.HTTPError:
            return Visit(outcome="unknown", reason="BROWSER_LOST")
        if response.status_code in (401, 422):
            return Visit(outcome="failed", reason="BROWSER_REFUSED")  # It did not start.
        if response.status_code != 200:
            return Visit(outcome="unknown", reason="BROWSER_LOST")
        return Visit.model_validate_json(response.content)
