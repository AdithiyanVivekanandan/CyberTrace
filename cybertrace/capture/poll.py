"""Fetches Telegram updates without a public address, for days when a webhook is not possible.

python -m cybertrace.capture.poll <connection_id>
"""

import argparse
import asyncio
import logging
import sys
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from cybertrace.capture.service import Capture
from cybertrace.connectors.base import MalformedDeliveryError
from cybertrace.connectors.registry import Connectors
from cybertrace.connectors.telegram import TelegramError
from cybertrace.core.config import CaptureSettings, DatabaseSettings, Settings, SettingsError
from cybertrace.core.http import create_http_client
from cybertrace.core.logging import LogEvent, configure_logging
from cybertrace.core.process import run_until_stopped
from cybertrace.core.secrets import SecretStore
from cybertrace.db.engines import process_pools

logger = logging.getLogger(__name__)
WAIT_S = 25
MAX_PAUSE_S = 60
AUTH_METHOD = "bot_token_poll"


class PollEvent(LogEvent):
    RECEIVED = "poll.received"
    FAILED = "poll.failed"


class NotPolledError(Exception):
    """This connection cannot be polled now."""


async def poll_once(capture: Capture, connection_id: UUID, wait_s: int = WAIT_S) -> int:
    """Fetch and store one batch. The cursor moves only after the evidence is committed.

    A crash before that fetches the same updates again, and the provider key makes them duplicates.
    """
    source = await capture.find_connection(connection_id)
    if (
        source is None
        or (source.provider, source.receive_mode) != ("telegram", "polling")
        or source.auth_state == "DISCONNECTED"
    ):
        raise NotPolledError
    connector = capture.connectors.telegram(source.secret_ref)
    body = await connector.get_updates(await capture.poll_cursor(connection_id), wait_s)
    elements, cursor = connector.parse_updates(body)
    if cursor is None:
        return 0
    await capture.store(source, connector, AUTH_METHOD, body, elements)
    await capture.move_poll_cursor(connection_id, cursor)
    return len(elements)


async def poll_forever(capture: Capture, connection_id: UUID) -> None:
    pause = 1
    while True:
        try:
            count = await poll_once(capture, connection_id)
        except (TelegramError, MalformedDeliveryError, NotPolledError, SQLAlchemyError) as error:
            logger.warning(PollEvent.FAILED, exc_info=error, extra={"connection_id": connection_id})
            asked = error.retry_after_s if isinstance(error, TelegramError) else None
            await asyncio.sleep(asked or pause)
            pause = min(pause * 2, MAX_PAUSE_S)
        else:
            pause = 1
            if count:
                fields = {"connection_id": connection_id, "count": count}
                logger.info(PollEvent.RECEIVED, extra=fields)


async def run(settings: CaptureSettings, databases: DatabaseSettings, connection_id: UUID) -> None:
    engines = process_pools("capture", databases)
    try:
        async with create_http_client() as http:
            secrets = SecretStore(settings.secrets_dir)
            connectors = Connectors(http, secrets, settings.telegram_api_url)
            await poll_forever(Capture(engines, connectors), connection_id)
    finally:
        for engine in engines.values():
            await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m cybertrace.capture.poll")
    parser.add_argument("connection_id", type=UUID)
    options = parser.parse_args()
    try:
        settings, databases = Settings.load(), DatabaseSettings.load()
        capture = CaptureSettings.load()
        work = run(capture, databases, options.connection_id)
    except SettingsError as error:
        sys.stderr.write(f"{error}\n")
        sys.exit(1)
    configure_logging(settings.log_level)
    run_until_stopped(work)


if __name__ == "__main__":
    main()
