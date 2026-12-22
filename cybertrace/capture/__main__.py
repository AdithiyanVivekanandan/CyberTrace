"""Runs capture for webhooks. Run: make capture"""

import sys

import uvicorn

from cybertrace.capture.app import create_app
from cybertrace.core.config import CaptureSettings, DatabaseSettings, Settings, SettingsError
from cybertrace.core.logging import configure_logging


def main() -> None:
    try:
        settings = Settings.load()
        capture = CaptureSettings.load()
        app = create_app(capture, DatabaseSettings.load())
    except SettingsError as error:
        sys.stderr.write(f"{error}\n")
        sys.exit(1)
    configure_logging(settings.log_level)
    uvicorn.run(
        app,
        host=capture.capture_host,
        port=capture.capture_port,
        log_config=None,
        access_log=False,
        server_header=False,
        timeout_graceful_shutdown=10,
    )


if __name__ == "__main__":
    main()
