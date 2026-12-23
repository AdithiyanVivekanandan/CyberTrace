"""Reads the text of an untrusted file in a child process with limits.

The child gets no environment, so no secret. It can only run out of its own memory and time.
"""

import asyncio
import io
import json
import resource
import sys
from collections.abc import Callable
from html.parser import HTMLParser
from typing import Literal
from uuid import UUID

from pypdf import PdfReader
from pypdf.errors import LimitReachedError

MAX_PAGES = 500  # The most that a document request may hold.
MAX_TEXT = 1_000_000  # Characters, the most that an agent request may hold.
MAX_OUTPUT_BYTES = 8_000_000
MEMORY_BYTES = 512 * 1024 * 1024
CPU_SECONDS = 10
WALL_SECONDS = 20.0
Kind = Literal["pdf", "html", "plain"]
BLOCKS = frozenset(
    [
        "address",
        "article",
        "br",
        "div",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "li",
        "p",
        "section",
        "table",
        "td",
        "th",
        "tr",
    ]
)
HIDDEN = frozenset({"script", "style", "noscript", "template", "svg"})


class Refused(Exception):
    """A file or page that is not taken. The reason is a code, never anything the file said."""

    def __init__(self, reason: str, retry: bool = False, event_id: UUID | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.retry = retry
        self.event_id = event_id


async def read_pages(kind: Kind, data: bytes, timeout_s: float = WALL_SECONDS) -> list[str]:
    """The text of each page of the file, read in a child process."""
    child = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-m",
        "cybertrace.capture.parsing",
        kind,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={},
    )
    try:
        async with asyncio.timeout(timeout_s):
            output = await exchange(child, data)
    except TimeoutError:
        raise Refused("TOO_SLOW") from None
    finally:
        if child.returncode is None:
            child.kill()
        await child.wait()
    if child.returncode != 0:
        raise Refused("UNREADABLE")  # It hit a limit that the system enforces by killing it.
    result = json.loads(output)
    if "refused" in result:
        raise Refused(result["refused"])
    pages: list[str] = result["pages"]
    return pages


async def exchange(child: asyncio.subprocess.Process, data: bytes) -> bytes:
    """Give the child the file and take its answer, which may not be larger than its limit."""
    if child.stdin is None or child.stdout is None:
        raise AssertionError("the child was started with pipes")
    try:
        child.stdin.write(data)
        await child.stdin.drain()
        child.stdin.close()
    except (BrokenPipeError, ConnectionResetError):
        pass  # The child ended early. Its exit code says so.
    output = bytearray()
    while chunk := await child.stdout.read(65_536):
        output += chunk
        if len(output) > MAX_OUTPUT_BYTES:
            raise Refused("TOO_MUCH_TEXT")
    await child.wait()
    return bytes(output)


def clean(text: str) -> str:
    """Text that the database can store. A form feed is kept for the breaks between pages."""
    text = text.replace("\x00", "").replace("\f", "\n")
    return text.encode("utf-8", "replace").decode("utf-8")


def pdf_pages(data: bytes) -> list[str]:
    reader = PdfReader(io.BytesIO(data), strict=False)
    if reader.is_encrypted:
        raise Refused("ENCRYPTED")
    if len(reader.pages) > MAX_PAGES:
        raise Refused("TOO_MANY_PAGES")
    if not reader.pages:
        raise Refused("BROKEN")
    pages, length = [], 0
    for page in reader.pages:
        pages.append(clean(page.extract_text()))
        length += len(pages[-1]) + 1
        if length > MAX_TEXT:
            raise Refused("TOO_MUCH_TEXT")
    return pages


class VisibleText(HTMLParser):
    """The text that a browser would show. Scripts and styles are left out."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in HIDDEN:
            self.hidden += 1
        elif tag in BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        elif tag in BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def plain_pages(data: bytes) -> list[str]:
    text = clean(data.decode("utf-8", "replace"))
    if len(text) > MAX_TEXT:
        raise Refused("TOO_MUCH_TEXT")
    return [text]


def html_pages(data: bytes) -> list[str]:
    parser = VisibleText()
    parser.feed(data.decode("utf-8", "replace"))
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).split("\n"))
    text = clean("\n".join(line for line in lines if line))
    if len(text) > MAX_TEXT:
        raise Refused("TOO_MUCH_TEXT")
    return [text]


READERS: dict[str, Callable[[bytes], list[str]]] = {
    "pdf": pdf_pages,
    "html": html_pages,
    "plain": plain_pages,
}


def limit() -> None:
    """Set before any untrusted byte is read. The system enforces these, not this code."""
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))


def main(kind: str) -> None:
    limit()
    data = sys.stdin.buffer.read()
    try:
        result: dict[str, object] = {"pages": READERS[kind](data)}
    except Refused as refused:
        result = {"refused": refused.reason}
    except (MemoryError, LimitReachedError):
        result = {"refused": "TOO_LARGE"}
    except Exception:  # noqa: BLE001 - a broken file can raise anything inside the PDF library
        result = {"refused": "BROKEN"}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode())


if __name__ == "__main__":
    main(sys.argv[1])
