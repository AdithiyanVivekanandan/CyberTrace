import io
import json
import logging
import subprocess
import sys
import threading
from collections.abc import Iterator
from uuid import UUID

import pytest

from cybertrace.core.logging import JsonFormatter, LogEvent, SafeStreamHandler, configure_logging

TOKEN = "123456789:" + "AAFakeTelegramTokenForTests"
PASSWORD = "fake-password-hunter2"  # noqa: S105 - fake value the filter must remove
MESSAGE_TEXT = "வணக்கம் 😀 please send the money"
SENSITIVE = [TOKEN, PASSWORD, MESSAGE_TEXT]
JOB_ID = UUID("00000000-0000-4000-8000-000000000001")
DIGEST = "ab" * 32


class Event(LogEvent):
    JOB_DONE = "job.done"


@pytest.fixture
def stream() -> Iterator[io.StringIO]:
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    hooks = sys.excepthook, sys.unraisablehook, threading.excepthook
    output = io.StringIO()
    configure_logging("DEBUG", stream=output)
    yield output
    root.handlers[:] = handlers
    root.setLevel(level)
    sys.excepthook, sys.unraisablehook, threading.excepthook = hooks
    logging.captureWarnings(False)


def read(stream: io.StringIO) -> dict[str, object]:
    line: dict[str, object] = json.loads(stream.getvalue())
    return line


def test_event_with_safe_fields_is_kept(stream: io.StringIO) -> None:
    extra = {"job_id": JOB_ID, "body_sha256": DIGEST, "attempt": 2}
    logging.getLogger("cybertrace.test").info(Event.JOB_DONE, extra=extra)
    line = read(stream)
    assert line["event"] == "job.done"
    assert line["level"] == "INFO"
    assert line["logger"] == "cybertrace.test"
    assert str(line["time"]).endswith("+00:00")
    assert line["job_id"] == str(JOB_ID)
    assert line["body_sha256"] == DIGEST
    assert line["attempt"] == 2


@pytest.mark.parametrize(
    ("value", "kept"),
    [(1.5, True), (10**400, True), (float("inf"), False), (float("-inf"), False)],
)
def test_only_numbers_that_json_can_hold_are_kept(
    stream: io.StringIO, value: float, kept: bool
) -> None:
    logging.getLogger("cybertrace.test").info(Event.JOB_DONE, extra={"duration_ms": value})
    line = read(stream)
    assert line["event"] == "job.done"
    assert ("duration_ms" in line) is kept


@pytest.mark.parametrize("secret", SENSITIVE)
def test_secret_in_message_or_argument_is_removed(stream: io.StringIO, secret: str) -> None:
    logger = logging.getLogger("cybertrace.test")
    logger.info(secret)
    logger.info("received %s", secret)
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert [line["event"] for line in lines] == ["message.dropped", "message.dropped"]
    assert all(line["source"].startswith("test_logging.py:") for line in lines)
    assert_absent(secret, stream)


@pytest.mark.parametrize("secret", SENSITIVE)
def test_argument_beside_a_known_event_is_removed(secret: str) -> None:
    # Formatted directly: pytest's own log handler raises on arguments without a placeholder.
    record = logging.LogRecord("x", logging.INFO, "x.py", 1, Event.JOB_DONE, (secret,), None)
    output = JsonFormatter().format(record)
    assert json.loads(output)["event"] == "job.done"
    assert_absent(secret, io.StringIO(output))


@pytest.mark.parametrize("secret", SENSITIVE)
@pytest.mark.parametrize("field", ["token", "text", "job_id", "body_sha256", "attempt"])
def test_secret_in_extra_field_is_removed(stream: io.StringIO, field: str, secret: str) -> None:
    logging.getLogger("cybertrace.test").info(Event.JOB_DONE, extra={field: secret})
    line = read(stream)
    assert field not in line
    assert line["dropped_fields"] == 1
    assert_absent(secret, stream)


@pytest.mark.parametrize("secret", SENSITIVE)
def test_secret_in_exception_is_removed(stream: io.StringIO, secret: str) -> None:
    try:
        raise ValueError(secret)
    except ValueError:
        logging.getLogger("cybertrace.test").exception(Event.JOB_DONE, stack_info=True)
    line = read(stream)
    assert line["error_type"] == "ValueError"
    assert "test_logging.py:" in str(line["error_at"])
    assert_absent(secret, stream)


def test_uncaught_exception_is_logged_without_its_message() -> None:
    code = (
        "from cybertrace.core.logging import configure_logging\n"
        "configure_logging('INFO')\n"
        f"raise RuntimeError({PASSWORD!r})\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=30, check=False
    )
    assert result.returncode == 1
    assert json.loads(result.stdout)["error_type"] == "RuntimeError"
    assert PASSWORD not in result.stdout + result.stderr


def test_unraisable_error_and_warning_omit_their_text() -> None:
    code = f"""
import warnings
from cybertrace.core.logging import configure_logging

class Broken:
    def __del__(self):
        raise ValueError({PASSWORD!r})

configure_logging("INFO")
Broken()
warnings.warn({PASSWORD!r})
"""
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=30, check=True
    )
    lines = [json.loads(line) for line in result.stdout.splitlines()]
    assert [line["event"] for line in lines] == ["process.uncaught_exception", "message.dropped"]
    assert lines[0]["error_type"] == "ValueError"
    assert PASSWORD not in result.stdout + result.stderr


def test_failed_write_does_not_print_the_message(capsys: pytest.CaptureFixture[str]) -> None:
    closed = io.StringIO()
    closed.close()
    record = logging.LogRecord("x", logging.INFO, "x.py", 1, PASSWORD, None, None)
    SafeStreamHandler(closed).emit(record)
    error = capsys.readouterr().err
    assert "log write failed" in error
    assert PASSWORD not in error


def assert_absent(secret: str, stream: io.StringIO) -> None:
    output = stream.getvalue()
    assert secret not in output
    assert json.dumps(secret)[1:-1] not in output
