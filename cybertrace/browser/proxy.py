"""The browser's only way out: a proxy that forwards to the allowed origin and nowhere else.

Redirects, frames, popups, images, scripts and websockets all pass here, so one check covers them.
"""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from urllib.parse import urlsplit

from cybertrace.core.browser import origin_of

MAX_HEAD_BYTES = 64_000
CONNECT_TIMEOUT_S = 10
REFUSED = b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"


class AllowProxy:
    def __init__(self, origin: str) -> None:
        allowed = origin_of(origin)
        if allowed is None:
            raise ValueError("not a web origin")
        self.scheme, self.host, self.port = allowed
        self.blocked: list[str] = []  # Where the page tried to go and could not.
        self.tasks: set[asyncio.Task[None]] = set()

    @contextlib.asynccontextmanager
    async def listen(self) -> AsyncIterator[str]:
        server = await asyncio.start_server(self.serve, "127.0.0.1", 0, limit=MAX_HEAD_BYTES)
        try:
            yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        finally:
            server.close()
            for task in self.tasks:
                task.cancel()
            await asyncio.gather(*self.tasks, return_exceptions=True)
            await server.wait_closed()

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if task := asyncio.current_task():
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            method, target, _ = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ", 2)
            tunnel = method == "CONNECT"
            if not self.allows(target, tunnel):
                self.blocked.append(target)
                writer.write(REFUSED)
                await writer.drain()
                return
            async with asyncio.timeout(CONNECT_TIMEOUT_S):
                far_reader, far_writer = await asyncio.open_connection(self.host, self.port)
            if tunnel:
                writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            else:
                far_writer.write(origin_form(head))
            try:
                await relay(reader, writer, far_reader, far_writer)
            finally:
                far_writer.close()
        except (OSError, TimeoutError, ValueError, asyncio.IncompleteReadError):
            pass  # The browser sees a failed request, which is what happened.
        except asyncio.LimitOverrunError:
            writer.write(REFUSED)
        finally:
            writer.close()

    def allows(self, target: str, tunnel: bool) -> bool:
        """A tunnel carries HTTPS or a websocket, so only its host and port can be checked."""
        if tunnel:
            found = origin_of(f"https://{target}")
            return found is not None and found[1:] == (self.host, self.port)
        return self.scheme == "http" and origin_of(target) == ("http", self.host, self.port)


def origin_form(head: bytes) -> bytes:
    """The request as the site expects it, and one request to each connection."""
    first, *headers = head.rstrip(b"\r\n").split(b"\r\n")
    method, target, version = first.split(b" ", 2)
    parts = urlsplit(target.decode("latin-1"))
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    dropped = (b"connection:", b"proxy-connection:", b"keep-alive:")
    kept = [line for line in headers if not line.lower().startswith(dropped)]
    upgrade = any(line.lower().startswith(b"upgrade:") for line in kept)
    kept.append(b"Connection: Upgrade" if upgrade else b"Connection: close")
    request = b" ".join((method, path.encode("latin-1"), version))
    return b"\r\n".join((request, *kept)) + b"\r\n\r\n"


async def relay(
    near_reader: asyncio.StreamReader,
    near_writer: asyncio.StreamWriter,
    far_reader: asyncio.StreamReader,
    far_writer: asyncio.StreamWriter,
) -> None:
    """Copy both ways until the site closes its side."""

    async def copy(source: asyncio.StreamReader, sink: asyncio.StreamWriter) -> None:
        while data := await source.read(65_536):
            sink.write(data)
            await sink.drain()

    upward = asyncio.create_task(copy(near_reader, far_writer))
    try:
        await copy(far_reader, near_writer)
    finally:
        upward.cancel()
        await asyncio.gather(upward, return_exceptions=True)
