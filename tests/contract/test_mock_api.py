"""openapi.json is current, and the mock server answers for every endpoint, status and error."""

import asyncio
import json
import re
from pathlib import Path
from typing import get_args

import httpx
import pytest
from cybertrace_contracts import names
from cybertrace_contracts.api import ErrorResponse, LiveUpdate
from cybertrace_contracts.names import ErrorCode
from fastapi import FastAPI
from fastapi.routing import APIRoute, APIRouter
from pydantic import BaseModel, TypeAdapter

from cybertrace.api.dependencies import SESSION_COOKIE
from cybertrace.api.errors import STATUS
from cybertrace.api.openapi import FILE, openapi_text
from cybertrace.domains.auth.router import router as auth
from cybertrace.domains.cases.router import router as cases
from cybertrace.domains.connections.router import router as connections
from cybertrace.domains.conversations.router import router as conversations
from cybertrace.domains.dispatch.router import router as dispatch
from cybertrace.domains.engagements.router import router as engagements
from cybertrace.domains.evidence.router import router as evidence
from cybertrace.domains.intelligence.router import router as intelligence
from cybertrace.domains.oversight.router import router as oversight
from cybertrace.domains.reports.router import router as reports
from cybertrace.domains.sources.router import router as sources
from cybertrace.domains.uploads.router import router as uploads
from cybertrace.mock.examples import BUILT, Example
from cybertrace.mock.server import FILES, STREAM_PATH, create_mock

ORIGIN = "http://localhost:5173"
DESIGN = Path("docs/design/01-database-design.md")
FILLED = "00000001-0000-4000-8000-000000000000"


@pytest.fixture
def mock() -> FastAPI:
    return create_mock([ORIGIN])


def ask(app: FastAPI, method: str, path: str, **headers: str) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://mock") as client:
            url = re.sub(r"\{\w+\}", FILLED, path)
            return await client.request(method, url, headers={"Origin": ORIGIN, **headers})

    return asyncio.run(send())


def models() -> dict[tuple[str, str], type[BaseModel] | None]:
    """The response model of every built endpoint."""
    routers: list[APIRouter] = [
        auth,
        cases,
        engagements,
        connections,
        dispatch,
        conversations,
        evidence,
        intelligence,
        oversight,
        uploads,
        sources,
        reports,
    ]
    return {
        (method, "/v1" + route.path): route.response_model
        for router in routers
        for route in router.routes
        if isinstance(route, APIRoute)
        for method in route.methods or ()
    }


def test_openapi_json_is_current() -> None:
    assert FILE.read_text(encoding="utf-8") == openapi_text(), "run: make openapi"


def test_every_built_endpoint_has_one_example() -> None:
    operations = [
        (method.upper(), path, next(iter(operation["responses"])))
        for path, item in json.loads(openapi_text())["paths"].items()
        for method, operation in item.items()
    ]
    # The stream and the download have no JSON body; the mock serves them with their own handlers.
    special = {("GET", STREAM_PATH, "200"), *[("GET", path, "200") for path in FILES]}
    assert special <= set(operations)
    assert sorted((item.method, item.path, str(item.status)) for item in BUILT) == sorted(
        set(operations) - special
    )


@pytest.mark.parametrize("example", BUILT, ids=lambda item: f"{item.method} {item.path}")
def test_built_examples_have_the_real_shape(example: Example) -> None:
    model = models().get((example.method, example.path))
    if model is None:
        assert example.status == 204 or example.path in ("/health", "/ready")
        return
    adapter = TypeAdapter(model)  # Some answers are a plain list of models.
    checked = adapter.validate_json(json.dumps(example.body))
    assert adapter.dump_python(checked, mode="json") == example.body


def test_the_design_has_no_endpoint_without_an_answer(mock: FastAPI) -> None:
    """Compares with the table in 01 section 14. Webhooks are for platforms, not the dashboard."""
    table = DESIGN.read_text(encoding="utf-8").split("## 14. API surface")[1].split("## 15.")[0]
    planned = set()
    for line in table.splitlines():
        if not line.startswith("| ") or "/hooks/" in line or "`CT" in line:
            continue
        for methods, path in re.findall(r"((?:`?(?:GET|POST)`?,? ?)+)`?(…?/[^`?]*)", line):
            for method in re.findall("GET|POST", methods):
                planned.add((method, re.sub(r"\{\w+\}", "{}", path).rsplit("…", 1)[-1]))
    served = [(item.method, re.sub(r"\{\w+\}", "{}", item.path)) for item in BUILT]
    paths = [str(getattr(route, "path", "")) for route in mock.routes]
    served += [("GET", re.sub(r"\{\w+\}", "{}", path)) for path in paths if "stream" in path]
    served += [("GET", re.sub(r"\{\w+\}", "{}", path)) for path in paths if "/raw" in path]
    served += [("GET", re.sub(r"\{\w+\}", "{}", path)) for path in paths if "export" in path]
    assert len(planned) > 35
    assert not [
        need
        for need in planned
        if not any(have[0] == need[0] and have[1].endswith(need[1]) for have in served)
    ]


@pytest.mark.parametrize("example", BUILT, ids=lambda item: f"{item.method} {item.path}")
def test_every_endpoint_answers(mock: FastAPI, example: Example) -> None:
    answer = ask(mock, example.method, example.path)
    assert answer.status_code == example.status
    assert (answer.json() if answer.content else None) == example.body
    refused = ask(mock, example.method, example.path + "?mock=UNAVAILABLE")
    assert refused.status_code == 503


@pytest.mark.parametrize("code", get_args(ErrorCode))
def test_every_error_can_be_shown(mock: FastAPI, code: ErrorCode) -> None:
    answer = ask(mock, "GET", f"/v1/me?mock={code}")
    assert answer.status_code == STATUS[code]
    assert ErrorResponse.model_validate_json(answer.content).error.code == code


@pytest.mark.parametrize(
    ("path", "field", "statuses"),
    [
        ("/v1/connections", "auth_state", names.ConnectionState),
        ("/v1/cases/{case_id}/engagements", "mode", names.EngagementMode),
        ("/v1/cases/{case_id}/proposals", "status", names.ProposalStatus),
        ("/v1/cases/{case_id}/dispatches", "status", names.DispatchStatus),
        ("/v1/cases/{case_id}/observations", "review_state", names.ReviewState),
        ("/v1/cases/{case_id}/links", "status", names.ReviewState),
        ("/v1/cases/{case_id}/jobs", "status", names.JobStatus),
    ],
)
def test_lists_show_every_status(mock: FastAPI, path: str, field: str, statuses: object) -> None:
    items = (ask(mock, "GET", path)).json()["items"]
    assert [item[field] for item in items] == list(get_args(statuses))
    assert (ask(mock, "GET", path + "?mock=EMPTY")).json()["items"] == []


def test_the_stream_continues_after_the_last_event(mock: FastAPI) -> None:
    path = "/v1/cases/{case_id}/stream"
    lines = (ask(mock, "GET", path)).text.splitlines()
    updates = [LiveUpdate.model_validate_json(line[6:]) for line in lines if line[:5] == "data:"]
    last = updates[-1].root.seq
    assert (ask(mock, "GET", path, **{"Last-Event-ID": str(last)})).text == ""
    assert (ask(mock, "GET", path, **{"Last-Event-ID": "x"})).status_code == 200


def test_login_cookie_and_browser_access(mock: FastAPI) -> None:
    login = ask(mock, "POST", "/v1/auth/login")
    assert login.headers["set-cookie"].startswith(f"{SESSION_COOKIE}=")
    assert login.headers["access-control-allow-origin"] == ORIGIN
    unknown = ask(mock, "GET", "/v1/nothing")
    assert ErrorResponse.model_validate_json(unknown.content).error.code == "NOT_FOUND"
    assert "POST /v1/cases" in (ask(mock, "GET", "/")).json()["built"]
