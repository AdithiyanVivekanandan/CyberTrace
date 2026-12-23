"""Step 15: the fetcher never reaches an internal address, whatever a name or a redirect says."""

import asyncio
from collections.abc import Callable, Iterator

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response
from starlette.routing import Route

from cybertrace.capture.fetch import MAX_PAGE_BYTES, Fetcher, is_public
from cybertrace.capture.parsing import Refused
from tests.serving import serve

INTERNAL = [
    "127.0.0.1",
    "127.8.9.10",
    "0.0.0.0",  # noqa: S104 - an address that must be refused
    "10.0.0.1",
    "172.16.0.1",
    "192.168.1.1",
    "169.254.169.254",
    "100.64.0.1",
    "224.0.0.1",
    "255.255.255.255",
    "::1",
    "::",
    "fe80::1",
    "fe80::1%eth0",
    "fc00::1",
    "fd00:ec2::254",
    "ff02::1",
    "::ffff:127.0.0.1",
    "::ffff:169.254.169.254",
    "::127.0.0.1",
    "64:ff9b::a9fe:a9fe",
    "2002:7f00:1::",
    "2001::1",
]


@pytest.mark.parametrize("address", INTERNAL)
def test_internal_addresses_are_not_public(address: str) -> None:
    assert not is_public(address)


@pytest.mark.parametrize("address", ["8.8.8.8", "1.1.1.1", "2606:4700:4700::1111"])
def test_addresses_on_the_internet_are_public(address: str) -> None:
    assert is_public(address)


def reason(url: str, fetcher: Fetcher) -> str:
    with pytest.raises(Refused) as refused:
        asyncio.run(fetcher.fetch(url))
    return refused.value.reason


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/",
        "http://127.1/",
        "http://2130706433/",
        "http://0x7f000001/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://169.254.169.254/latest/meta-data/",
        "https://8.8.8.8:22/",
    ],
)
def test_addresses_that_lead_inside_are_blocked(url: str) -> None:
    assert reason(url, Fetcher()) == "BLOCKED_ADDRESS"


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "ftp://shop.example/", "http://user:pw@shop.example/", "http:///x"],
)
def test_addresses_that_are_not_plain_web_pages_are_refused(url: str) -> None:
    assert reason(url, Fetcher()) == "BAD_ADDRESS"


class Site:
    """A web site on this machine. Only this test's fetcher is allowed to reach it."""

    def __init__(self) -> None:
        self.hosts: list[str] = []

    def app(self) -> Starlette:
        return Starlette(routes=[Route("/{path:path}", self.answer)])

    async def answer(self, request: Request) -> Response:
        self.hosts.append(request.headers["host"])
        path = request.path_params["path"]
        if path.startswith("to/"):
            return Response(status_code=302, headers={"location": path.removeprefix("to/")})
        if path == "loop":
            return Response(status_code=302, headers={"location": "/loop"})
        if path == "large":
            return PlainTextResponse("a" * (MAX_PAGE_BYTES + 1))
        if path == "packed":
            return Response(b"x", headers={"content-encoding": "gzip"})
        if path == "private":
            return Response(status_code=403)
        return PlainTextResponse("a page")


@pytest.fixture(scope="module")
def site() -> Iterator[tuple[Site, str, int]]:
    found = Site()
    with serve(found.app()) as url:
        port = int(url.rsplit(":", 1)[1])
        yield found, f"http://shop.test:{port}", port


def local(address: str) -> bool:
    """What the real check allows, and the one address that the test site listens on."""
    return address == "127.0.0.1" or is_public(address)


def fetcher(port: int, answers: Callable[[], list[str]] = lambda: ["127.0.0.1"]) -> Fetcher:
    async def resolve(host: str, port_: int) -> list[str]:
        return answers() if host == "shop.test" else [host]

    return Fetcher(resolve=resolve, allowed=local, ports=frozenset({port}))


def test_a_page_is_fetched_from_the_checked_address(site: tuple[Site, str, int]) -> None:
    found, url, port = site
    found.hosts.clear()
    page = asyncio.run(fetcher(port).fetch(f"{url}/offer"))
    assert page == b"a page"
    assert found.hosts == [f"shop.test:{port}"]  # The site is still asked by its name.


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("to/http://169.254.169.254/", "BLOCKED_ADDRESS"),
        ("to/http://10.0.0.1/", "BLOCKED_ADDRESS"),
        ("to/file:///etc/passwd", "BAD_ADDRESS"),
        ("loop", "TOO_MANY_REDIRECTS"),
        ("large", "TOO_LARGE"),
        ("packed", "ENCODED_PAGE"),
        ("private", "HTTP_403"),
    ],
)
def test_what_a_site_answers_cannot_lead_inside(
    site: tuple[Site, str, int], path: str, expected: str
) -> None:
    _, url, port = site
    assert reason(f"{url}/{path}", fetcher(port)) == expected


def test_one_internal_answer_among_public_ones_blocks_the_name(
    site: tuple[Site, str, int],
) -> None:
    found, url, port = site
    found.hosts.clear()
    mixed = fetcher(port, lambda: ["127.0.0.1", "10.0.0.1"])
    assert reason(f"{url}/offer", mixed) == "BLOCKED_ADDRESS"
    assert found.hosts == []


def test_a_name_that_changes_its_answer_is_checked_again_at_each_step(
    site: tuple[Site, str, int],
) -> None:
    found, url, port = site
    found.hosts.clear()
    answers = iter([["127.0.0.1"], ["10.0.0.5"]])
    changing = fetcher(port, lambda: next(answers))
    assert reason(f"{url}/to/{url}/offer", changing) == "BLOCKED_ADDRESS"
    assert len(found.hosts) == 1  # One name lookup for each request, and no second request.
