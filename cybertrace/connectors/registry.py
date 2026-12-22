import httpx

from cybertrace.connectors.base import Connector
from cybertrace.connectors.simulated import SimulatedConnector
from cybertrace.connectors.telegram import TelegramConnector
from cybertrace.core.secrets import SecretStore


class Connectors:
    """Opens the connector of a connection, with the secrets that the operator has stored."""

    def __init__(
        self, http: httpx.AsyncClient, secrets: SecretStore, telegram_api_url: str
    ) -> None:
        self.http = http
        self.secrets = secrets
        self.telegram_api_url = telegram_api_url

    def open(self, provider: str, secret_ref: str | None) -> Connector | None:
        """Nothing means that this platform has no connector yet."""
        if provider == "simulated":
            return SimulatedConnector(self.secrets.read(secret_ref, "webhook"))
        if provider == "telegram":
            return self.telegram(secret_ref)
        return None

    def telegram(self, secret_ref: str | None) -> TelegramConnector:
        return TelegramConnector(
            self.http,
            self.telegram_api_url,
            self.secrets.read(secret_ref, "token"),
            self.secrets.read(secret_ref, "webhook"),
        )
