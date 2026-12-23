from dataclasses import dataclass

import httpx

from cybertrace.connectors.base import Connector
from cybertrace.connectors.instagram import InstagramConnector
from cybertrace.connectors.messenger import MessengerConnector
from cybertrace.connectors.meta import MetaConnector
from cybertrace.connectors.simulated import SimulatedConnector
from cybertrace.connectors.telegram import TelegramConnector
from cybertrace.connectors.whatsapp import WhatsAppConnector
from cybertrace.connectors.x import XConnector
from cybertrace.core.config import CaptureSettings
from cybertrace.core.secrets import SecretStore


@dataclass(frozen=True)
class ApiUrls:
    """The platforms' own addresses. Only tests use others."""

    telegram: str = "https://api.telegram.org"
    graph: str = "https://graph.facebook.com"
    instagram: str = "https://graph.instagram.com"
    x: str = "https://api.x.com"

    def of(self, provider: str) -> str | None:
        names = {
            "telegram": self.telegram,
            "whatsapp": self.graph,
            "messenger": self.graph,
            "instagram": self.instagram,
            "x": self.x,
        }
        url = names.get(provider)
        return url.rstrip("/") if url else None


class Connectors:
    """Opens the connector of a connection, with the secrets that the operator has stored."""

    def __init__(self, http: httpx.AsyncClient, secrets: SecretStore, urls: ApiUrls) -> None:
        self.http = http
        self.secrets = secrets
        self.urls = urls

    def open(self, provider: str, secret_ref: str | None, account_ref: str) -> Connector | None:
        """Nothing means that this platform has no connector yet."""
        token = self.secrets.read(secret_ref, "token")
        webhook = self.secrets.read(secret_ref, "webhook")
        if provider == "simulated":
            return SimulatedConnector(webhook)
        if provider == "telegram":
            return self.telegram(secret_ref)
        if provider == "x":
            return XConnector(self.http, self.urls.x, account_ref, token, webhook)
        meta: dict[str, type[MetaConnector]] = {
            "whatsapp": WhatsAppConnector,
            "messenger": MessengerConnector,
            "instagram": InstagramConnector,
        }
        if provider not in meta:
            return None
        url = self.urls.instagram if provider == "instagram" else self.urls.graph
        verify_token = self.secrets.read(secret_ref, "verify")
        return meta[provider](self.http, url, account_ref, token, webhook, verify_token)

    def telegram(self, secret_ref: str | None) -> TelegramConnector:
        return TelegramConnector(
            self.http,
            self.urls.telegram,
            self.secrets.read(secret_ref, "token"),
            self.secrets.read(secret_ref, "webhook"),
        )

    @classmethod
    def configured(cls, http: httpx.AsyncClient, settings: CaptureSettings) -> "Connectors":
        urls = ApiUrls(
            str(settings.telegram_api_url),
            str(settings.graph_api_url),
            str(settings.instagram_api_url),
            str(settings.x_api_url),
        )
        return cls(http, SecretStore(settings.secrets_dir), urls)

    def official(self, provider: str) -> bool:
        """Whether calls for this platform really go to the platform."""
        url = self.urls.of(provider)
        return url is not None and url == ApiUrls().of(provider)
