"""Sends what is allowed to be sent. Run: make dispatcher"""

from cybertrace.connectors.registry import Connectors
from cybertrace.core.config import CaptureSettings, DatabaseSettings
from cybertrace.core.http import create_http_client
from cybertrace.core.secrets import SecretStore
from cybertrace.dispatcher.service import Dispatcher
from cybertrace.runtime import Pools, Serve, repeat, run_service

IDLE_S = 0.2


def prepare(databases: DatabaseSettings) -> Serve:
    settings = CaptureSettings.load()

    async def serve(engines: Pools) -> None:
        async with create_http_client() as http:
            secrets = SecretStore(settings.secrets_dir)
            connectors = Connectors(http, secrets, settings.telegram_api_url)
            dispatcher = Dispatcher(engines, connectors)

            async def work() -> float:
                return 0 if await dispatcher.run_once() else IDLE_S

            await repeat(work)

    return serve


if __name__ == "__main__":
    run_service("dispatcher", prepare)
