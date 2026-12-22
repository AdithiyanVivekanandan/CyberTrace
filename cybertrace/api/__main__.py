"""Runs the API. Run: make api"""

import sys

import uvicorn

from cybertrace.api.app import create_app
from cybertrace.core.config import ApiSettings, DatabaseSettings, Settings, SettingsError
from cybertrace.core.logging import configure_logging


def main() -> None:
    try:
        settings = Settings.load()
        api = ApiSettings.load()
        app = create_app(api, DatabaseSettings.load())
    except SettingsError as error:
        sys.stderr.write(f"{error}\n")
        sys.exit(1)
    configure_logging(settings.log_level)
    # Uvicorn's own log setup and access log would write raw text, so both are off.
    # Behind a proxy on another host, set FORWARDED_ALLOW_IPS to its address, so that login limits
    # count the real client.
    uvicorn.run(
        app,
        host=api.api_host,
        port=api.api_port,
        log_config=None,
        access_log=False,
        server_header=False,
        timeout_graceful_shutdown=10,
    )


if __name__ == "__main__":
    main()
