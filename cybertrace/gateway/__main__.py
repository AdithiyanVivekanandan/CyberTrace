"""Runs the shared model gateway. Run: make gateway"""

import sys

import uvicorn

from cybertrace.core.config import GatewaySettings, Settings, SettingsError
from cybertrace.core.logging import configure_logging
from cybertrace.gateway.app import create_app


def main() -> None:
    try:
        settings = Settings.load()
        gateway = GatewaySettings.load()
    except SettingsError as error:
        sys.stderr.write(f"{error}\n")
        sys.exit(1)
    configure_logging(settings.log_level)
    uvicorn.run(
        create_app(gateway),
        host=gateway.gateway_host,
        port=gateway.gateway_port,
        log_config=None,
        access_log=False,
        server_header=False,
        timeout_graceful_shutdown=10,
    )


if __name__ == "__main__":
    main()
