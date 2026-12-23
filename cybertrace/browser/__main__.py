"""Runs the browser process. Run: make browser"""

import sys

import uvicorn

from cybertrace.browser.app import create_app
from cybertrace.core.config import BrowserSettings, Settings, SettingsError
from cybertrace.core.logging import configure_logging


def main() -> None:
    try:
        settings = Settings.load()
        browser = BrowserSettings.load()
        app = create_app(browser)
    except SettingsError as error:
        sys.stderr.write(f"{error}\n")
        sys.exit(1)
    configure_logging(settings.log_level)
    uvicorn.run(
        app,
        host=browser.browser_host,
        port=browser.browser_port,
        log_config=None,
        access_log=False,
        server_header=False,
        timeout_graceful_shutdown=10,
    )


if __name__ == "__main__":
    main()
