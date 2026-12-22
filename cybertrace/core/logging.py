"""JSON logs that hold only event names, IDs, digests and numbers.

Everything else is dropped, because free text cannot be checked for secrets or message text.
"""

import json
import logging
import math
import re
import sys
import threading
import traceback
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from types import TracebackType
from typing import TextIO, override
from uuid import UUID

NUMBER_FIELDS = frozenset({"attempt", "count", "duration_ms", "status_code"})
DIGEST = re.compile(r"[0-9a-f]{64}")
STANDARD_FIELDS = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime"}


class LogEvent(StrEnum):
    """Base for event names. Subclass it per domain; plain strings are never logged."""


class CoreEvent(LogEvent):
    MESSAGE_DROPPED = "message.dropped"
    UNCAUGHT_EXCEPTION = "process.uncaught_exception"


def safe_value(name: str, value: object) -> str | int | float | None:
    """Return the value if this field may be logged, otherwise None."""
    if name in NUMBER_FIELDS and isinstance(value, int | float):
        # JSON has no NaN or infinity.
        return None if isinstance(value, float) and not math.isfinite(value) else value
    if name.endswith("_id") and isinstance(value, UUID):
        return str(value)
    if name.endswith("_sha256") and isinstance(value, str) and DIGEST.fullmatch(value):
        return value
    return None


def safe_payload(record: logging.LogRecord) -> dict[str, object]:
    """Filter a log record down to what may be written."""
    known = isinstance(record.msg, LogEvent)
    payload: dict[str, object] = {
        "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
        "level": record.levelname,
        "logger": record.name,
        "source": f"{record.filename}:{record.lineno}",
        "event": str(record.msg) if known else CoreEvent.MESSAGE_DROPPED.value,
    }
    extra = {name: value for name, value in vars(record).items() if name not in STANDARD_FIELDS}
    fields = {name: safe_value(name, value) for name, value in extra.items()}
    kept = {name: value for name, value in fields.items() if value is not None}
    payload |= kept
    if len(kept) < len(extra):
        payload["dropped_fields"] = len(extra) - len(kept)
    if record.exc_info and record.exc_info[0]:
        payload["error_type"] = record.exc_info[0].__name__
        payload["error_at"] = [
            f"{Path(frame.filename).name}:{frame.lineno}"
            for frame in traceback.extract_tb(record.exc_info[2])
        ]
    return payload


class JsonFormatter(logging.Formatter):
    @override
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(safe_payload(record))


class SafeStreamHandler(logging.StreamHandler[TextIO]):
    @override
    def handleError(self, record: logging.LogRecord) -> None:
        """Report a failed write. The standard version prints the message and its arguments."""
        error = sys.exc_info()[0]
        name = error.__name__ if error else "unknown"
        sys.stderr.write(f"log write failed: {name} at {record.filename}:{record.lineno}\n")


def log_uncaught(
    kind: type[BaseException], error: BaseException | None, trace: TracebackType | None
) -> None:
    error = error or BaseException()  # Python may omit it when memory is low.
    logging.getLogger(__name__).critical(
        CoreEvent.UNCAUGHT_EXCEPTION, exc_info=(kind, error, trace)
    )


def log_uncaught_in_thread(details: threading.ExceptHookArgs) -> None:
    if not issubclass(details.exc_type, SystemExit):
        log_uncaught(details.exc_type, details.exc_value, details.exc_traceback)


def remove_other_handlers() -> None:
    """Send existing named loggers to the root handler only. Their own handlers write raw text."""
    for logger in list(logging.root.manager.loggerDict.values()):
        if isinstance(logger, logging.Logger):
            logger.handlers.clear()
            logger.propagate = True


def configure_logging(level: str, stream: TextIO | None = None) -> None:
    """Send this process's logs, warnings and uncaught exceptions through the safe formatter.

    Call it after libraries have set up their own logging: handlers added later are not removed.
    """
    handler = SafeStreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.setLevel(level)  # The root level alone does not limit records from named loggers.
    logging.basicConfig(level=level, handlers=[handler], force=True)
    remove_other_handlers()
    logging.captureWarnings(True)
    sys.excepthook = log_uncaught
    sys.unraisablehook = lambda details: log_uncaught(
        details.exc_type, details.exc_value, details.exc_traceback
    )
    threading.excepthook = log_uncaught_in_thread
