"""Fetches one approved page without ever reaching an internal address.

The name is resolved once for each step, every answer must be public, and the connection goes to
the address that was checked. A name that changes its answer cannot change where we connect.
"""

import asyncio
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from ipaddress import IPv6Address, ip_address, ip_network

import httpx

from cybertrace.capture.parsing import Refused

MAX_PAGE_BYTES = 2_000_000
MAX_REDIRECTS = 5
TIMEOUT_S = 15.0
DEFAULT_PORTS = {"http": 80, "https": 443}
REDIRECTS = frozenset({301, 302, 303, 307, 308})
USER_AGENT = "CyberTrace-fetcher/1"
# IPv6 forms that carry an IPv4 address inside, so a public-looking address can be an internal one.
EMBEDDED = tuple(
    ip_network(network)
    for network in ("::/96", "64:ff9b::/96", "64:ff9b:1::/48", "2001::/32", "2002::/16")
)
Resolve = Callable[[str, int], Awaitable[list[str]]]
Allowed = Callable[[str], bool]


async def resolve_host(host: str, port: int) -> list[str]:
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise Refused("UNREACHABLE", retry=True) from None
    return [str(item[4][0]) for item in found]


def is_public(address: str) -> bool:
    """Not private, loopback, link-local, metadata, multicast or reserved, in IPv4 or IPv6."""
    ip = ip_address(address)
    if isinstance(ip, IPv6Address):
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif any(ip in network for network in EMBEDDED):
            return False
    return ip.is_global and not ip.is_multicast


@dataclass(frozen=True)
class Fetcher:
    resolve: Resolve = resolve_host
    allowed: Allowed = is_public
    ports: frozenset[int] = frozenset(DEFAULT_PORTS.values())
    timeout_s: float = TIMEOUT_S

    async def fetch(self, url: str) -> bytes:
        """The bytes of the page, after any redirects."""
        try:
            async with asyncio.timeout(self.timeout_s):
                for _ in range(MAX_REDIRECTS + 1):
                    status, location, body = await self.get(url)
                    if status == 200:
                        return body
                    if status not in REDIRECTS or not location:
                        raise Refused(f"HTTP_{status}", retry=status >= 500)
                    url = str(httpx.URL(url).join(location))
        except TimeoutError:
            raise Refused("UNREACHABLE", retry=True) from None
        except httpx.InvalidURL:
            raise Refused("BAD_ADDRESS") from None
        except httpx.HTTPError:
            raise Refused("UNREACHABLE", retry=True) from None
        raise Refused("TOO_MANY_REDIRECTS")

    async def get(self, url: str) -> tuple[int, str | None, bytes]:
        """One request to a checked address: the status, where it redirects to, and the body."""
        target = httpx.URL(url)
        if target.scheme not in DEFAULT_PORTS or target.userinfo or not target.host:
            raise Refused("BAD_ADDRESS")
        host = target.raw_host.decode("ascii")
        port = target.port or DEFAULT_PORTS[target.scheme]
        if port not in self.ports:
            raise Refused("BLOCKED_ADDRESS")
        addresses = await self.resolve(host, port)
        if not addresses or not all(self.allowed(address) for address in addresses):
            raise Refused("BLOCKED_ADDRESS")
        headers = {
            "Host": target.netloc.decode("ascii"),
            "Accept": "text/html, text/plain",
            "Accept-Encoding": "identity",
            "User-Agent": USER_AGENT,
        }
        # A client of its own, so no connection is ever reused for another name.
        async with (
            httpx.AsyncClient(trust_env=False, follow_redirects=False) as http,
            http.stream(
                "GET",
                target.copy_with(host=addresses[0]),
                headers=headers,
                extensions={"sni_hostname": host},  # TLS still checks the certificate's name.
            ) as response,
        ):
            if response.status_code != 200:
                return response.status_code, response.headers.get("location"), b""
            if response.headers.get("content-encoding", "identity") != "identity":
                raise Refused("ENCODED_PAGE")
            body = bytearray()
            async for chunk in response.aiter_raw():
                body += chunk
                if len(body) > MAX_PAGE_BYTES:
                    raise Refused("TOO_LARGE")
            return 200, None, bytes(body)
