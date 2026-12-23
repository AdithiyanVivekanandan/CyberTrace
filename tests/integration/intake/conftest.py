"""A real intake process, a web site that it may fetch from, and an API that uses it."""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field

import httpx
import pytest
from pydantic import SecretStr
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, Response
from starlette.routing import Route

from cybertrace.agents.team import build_team
from cybertrace.api.app import create_app as create_api
from cybertrace.capture.fetch import Fetcher, is_public
from cybertrace.capture.intake import create_app as create_intake
from cybertrace.core.config import ApiSettings, IntakeSettings
from cybertrace.core.intake import IntakeClient
from cybertrace.evidence.reader import EvidenceReader
from cybertrace.worker.graph import Step
from cybertrace.worker.steps import build_steps
from cybertrace.worker.tools import Tools
from tests.conftest import PostgresServer
from tests.integration.api.conftest import ORIGIN, Api
from tests.integration.evidence import relay_all
from tests.integration.worker.harness import ScriptedModel, Steps, forget_jobs
from tests.serving import serve

SECRET = "test-intake-secret"  # noqa: S105 - a fake secret
PAGE = (
    "<html><head><title>Shop</title></head><body><script>var x = '9999999999';</script>"
    "<p>Call our desk on 98765 43210</p></body></html>"
)


@dataclass
class Site:
    visits: list[str] = field(default_factory=list)
    url: str = ""

    def app(self) -> Starlette:
        return Starlette(routes=[Route("/{path:path}", self.answer)])

    async def answer(self, request: Request) -> Response:
        path = request.path_params["path"]
        self.visits.append(path)
        if path == "inward":
            return Response(status_code=302, headers={"location": "http://169.254.169.254/"})
        if path == "busy":
            return Response(status_code=503)
        if path == "endless":
            return HTMLResponse("<p>" + "word " * 250_000 + "</p>")
        return HTMLResponse(PAGE)


@pytest.fixture(scope="session")
def site() -> Iterator[Site]:
    found = Site()
    with serve(found.app()) as url:
        found.url = url.replace("127.0.0.1", "shop.test")
        yield found


async def resolve(host: str, port: int) -> list[str]:
    return ["127.0.0.1"] if host == "shop.test" else [host]


@pytest.fixture(scope="session")
def intake_url(migrated_server: PostgresServer, site: Site) -> Iterator[str]:
    port = int(site.url.rsplit(":", 1)[1])
    fetcher = Fetcher(
        resolve=resolve,
        allowed=lambda address: address == "127.0.0.1" or is_public(address),
        ports=frozenset({port}),
    )
    settings = IntakeSettings(intake_secret=SecretStr(SECRET))
    with serve(create_intake(settings, migrated_server.settings(), fetcher)) as url:
        yield url


@pytest.fixture(scope="session")
def api_with_intake(migrated_server: PostgresServer, intake_url: str) -> Iterator[str]:
    settings = ApiSettings(
        allowed_origins=[ORIGIN], intake_url=intake_url, intake_secret=SecretStr(SECRET)
    )
    with serve(create_api(settings, migrated_server.settings())) as url:
        yield url


@pytest.fixture
def api(api_with_intake: str, migrated_server: PostgresServer) -> Iterator[Api]:
    found = Api(api_with_intake, migrated_server)
    yield found
    found.client.close()


@pytest.fixture(autouse=True)
def only_own_jobs(migrated_server: PostgresServer) -> None:
    """Other tests leave events and jobs behind. A worker here would run them."""
    relay_all(migrated_server)
    forget_jobs(migrated_server)


@pytest.fixture
def steps(intake_url: str) -> Steps:
    """The steps a worker really runs, with intake to fetch pages."""

    def build(engines: Mapping) -> dict[str, Sequence[Step]]:  # type: ignore[type-arg]
        # Each drain has its own event loop, so no connection may be kept from one to the next.
        http = httpx.AsyncClient(limits=httpx.Limits(max_keepalive_connections=0))
        client = IntakeClient(http, intake_url, SecretStr(SECRET))
        tools = Tools(EvidenceReader(engines), build_team(), ScriptedModel(), client)
        return build_steps(tools)

    return build
