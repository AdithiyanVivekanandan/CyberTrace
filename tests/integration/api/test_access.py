"""Every endpoint, as every kind of caller. A new endpoint needs a row here."""

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from pydantic import JsonValue

from cybertrace.domains.stream import service as stream
from tests.conftest import PostgresServer
from tests.integration.api.conftest import Api
from tests.integration.api.world import ACTORS, DRAFT, People, World, add_people, add_world, send

PUBLIC = {("GET", "/health"), ("GET", "/ready"), ("POST", "/v1/auth/login")}
CASE = "/v1/cases/{case_id}"
DRAFT_SHA256 = hashlib.sha256(DRAFT.encode()).hexdigest()
SOON = (datetime.now(UTC) + timedelta(days=1)).isoformat()


@dataclass(frozen=True)
class Row:
    method: str
    path: str
    statuses: str  # One per actor, in the order of ACTORS.
    body: JsonValue = None


#                          lead mem view non  sup  dis  other
ANYONE_READS = "200 200 200 200 200 401 200"
MEMBERS_READ = "200 200 200 404 404 401 404"
MEMBERS_CREATE = "201 201 403 403 403 401 403"
MEMBERS_DO = "200 200 403 403 403 401 403"
JOB_REQUEST = "202 202 403 403 403 401 403"
LEAD_CREATES = "201 403 403 403 403 401 403"
LEAD_DOES = "200 403 403 403 403 401 403"
ROWS = [
    Row("POST", "/v1/auth/logout", "204 204 204 204 204 204 204"),
    Row("GET", "/v1/me", ANYONE_READS),
    Row("GET", "/v1/cases", ANYONE_READS),
    Row(
        "POST",
        "/v1/cases",
        "201 201 201 201 201 401 201",
        {"case_ref": "NEW-{unique}", "title": "New"},
    ),
    Row("GET", CASE, MEMBERS_READ),
    Row("POST", CASE + "/members", LEAD_CREATES, {"email": "{colleague}", "role": "viewer"}),
    Row("GET", CASE + "/leads", MEMBERS_READ),
    Row("POST", CASE + "/leads", MEMBERS_CREATE, {"kind": "phone", "value": "98765 43210"}),
    Row("GET", CASE + "/participants", MEMBERS_READ),
    Row(
        "POST",
        CASE + "/participants",
        MEMBERS_CREATE,
        {"label": "B", "consent_ref": "FORM-2", "consent_at": "2026-12-01T00:00:00Z"},
    ),
    Row(
        "POST",
        CASE + "/participants/{participant_id}/consent-revocations",
        MEMBERS_DO,
        {"reason": "asked to stop"},
    ),
    Row("GET", CASE + "/engagements", MEMBERS_READ),
    Row(
        "POST",
        CASE + "/engagements",
        MEMBERS_CREATE,
        {
            "participant_id": "{participant_id}",
            "connection_id": "{connection_id}",
            "objective": "test",
            "expires_at": SOON,
        },
    ),
    Row(
        "POST",
        CASE + "/engagements/{engagement_id}/commands",
        LEAD_DOES,
        {"command": "approve", "expected_epoch": 1},
    ),
    Row(
        "POST",
        CASE + "/engagements/{engagement_id}/routes",
        MEMBERS_CREATE,
        {"provider_thread_ref": "thread-a"},
    ),
    Row("GET", CASE + "/dispatches", MEMBERS_READ),
    # The engagement is still PENDING and the send is not UNKNOWN: whoever may act gets 422.
    Row(
        "POST",
        CASE + "/threads/{thread_id}/manual-replies",
        "422 422 403 403 403 401 403",
        {"text": "hello", "expected_epoch": 1},
    ),
    Row(
        "POST",
        CASE + "/dispatches/{dispatch_id}/reconcile",
        "422 422 403 403 403 401 403",
        {"outcome": "failed", "note": "checked on the phone"},
    ),
    Row("GET", CASE + "/threads", MEMBERS_READ),
    Row("GET", CASE + "/threads/{thread_id}/turns", MEMBERS_READ),
    Row("GET", CASE + "/proposals", MEMBERS_READ),
    Row(
        "POST",
        CASE + "/proposals/{proposal_id}/reviews",
        MEMBERS_CREATE,
        {"decision": "approve", "expected_epoch": 1, "draft_sha256": DRAFT_SHA256},
    ),
    Row("GET", CASE + "/observations", MEMBERS_READ),
    Row("GET", CASE + "/observations/{observation_id}/source", MEMBERS_READ),
    Row("GET", CASE + "/observations/{observation_id}/cross-case-matches", MEMBERS_READ),
    Row(
        "POST",
        CASE + "/observations/{observation_id}/reviews",
        MEMBERS_CREATE,
        {"decision": "accept", "expected_state": "PENDING"},
    ),
    Row("GET", CASE + "/links", MEMBERS_READ),
    Row(
        "POST",
        CASE + "/links/{link_id}/reviews",
        MEMBERS_CREATE,
        {"decision": "accept", "revision": 1, "expected_status": "PENDING", "rationale": "seen"},
    ),
    Row("GET", CASE + "/assessments", MEMBERS_READ),
    Row("GET", CASE + "/accounts/{account_id}/profile", MEMBERS_READ),
    Row("GET", CASE + "/events/{event_id}", MEMBERS_READ),
    Row("GET", CASE + "/receipts/{receipt_id}/raw", MEMBERS_READ),
    Row("GET", CASE + "/jobs", MEMBERS_READ),
    Row("GET", CASE + "/audit", MEMBERS_READ),
    Row(
        "POST",
        CASE + "/remarks",
        MEMBERS_CREATE,
        {"target_kind": "case", "target_id": "{case_id}", "body": "Ask about delivery."},
    ),
    Row("GET", CASE + "/remarks", MEMBERS_READ),
    Row("GET", CASE + "/stream", MEMBERS_READ),
    # This API has no intake secret, so whoever may upload is told that uploads are off.
    Row("POST", CASE + "/uploads", "503 503 403 403 403 401 403"),
    Row("GET", CASE + "/sources", MEMBERS_READ),
    Row("POST", CASE + "/sources", MEMBERS_CREATE, {"url": "https://shop.example/page"}),
    Row("POST", CASE + "/sources/{source_id}/approve", LEAD_DOES),
    Row("POST", CASE + "/sources/{source_id}/revoke", MEMBERS_DO),
    Row("POST", CASE + "/snapshots", JOB_REQUEST),
    Row("GET", CASE + "/snapshots", MEMBERS_READ),
    Row("GET", CASE + "/snapshots/{snapshot_id}", MEMBERS_READ),
    Row("POST", CASE + "/snapshots/{snapshot_id}/reports", JOB_REQUEST),
    Row("GET", CASE + "/reports", MEMBERS_READ),
    Row("POST", CASE + "/reports/{report_id}/release", LEAD_DOES),
    Row("GET", CASE + "/exports/{export_id}", MEMBERS_READ),
    Row("GET", "/v1/connections", ANYONE_READS),
    Row("GET", "/v1/connections/{connection_id}", "200 200 200 200 200 401 404"),
    Row(
        "POST",
        "/v1/connections",
        "403 403 403 403 201 401 201",
        {
            "provider": "simulated",
            "label": "x",
            "account_ref": "{unique}",
            "receive_mode": "fixture",
        },
    ),
    Row("POST", "/v1/connections/{connection_id}/verify", "403 403 403 403 200 401 404"),
    Row("POST", "/v1/connections/{connection_id}/disconnect", "403 403 403 403 200 401 404"),
]


@pytest.fixture(scope="module")
def people(api_url: str, migrated_server: PostgresServer) -> People:
    api = Api(api_url, migrated_server)
    try:
        return add_people(api)
    finally:
        api.client.close()


def fill(body: JsonValue, world: World, people: People) -> JsonValue:
    if not isinstance(body, dict):
        return body
    names = {name: str(value) for name, value in vars(world).items()}
    names |= {"colleague": people.users["non-member"].email, "unique": str(world.case_id)}
    return {
        field: value.format(**names) if isinstance(value, str) else value
        for field, value in body.items()
    }


def test_every_endpoint_has_a_row(api_app: FastAPI) -> None:
    operations = {
        (method.upper(), path)
        for path, item in api_app.openapi()["paths"].items()
        for method in item
    }
    assert operations == PUBLIC | {(row.method, row.path) for row in ROWS}


@pytest.mark.parametrize("actor", ACTORS)
@pytest.mark.parametrize("row", ROWS, ids=lambda row: f"{row.method} {row.path}")
def test_access(
    api: Api, people: People, row: Row, actor: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stream, "MAX_AGE_S", 0)  # A stream that opens also ends.
    world = add_world(api, people)
    token = people.tokens[actor]
    if row.path.endswith("/logout"):
        token = api.log_in(people.users[actor]) if actor != "disabled" else token
    expected = int(row.statuses.split()[ACTORS.index(actor)])
    response = send(api, token, row.method, world.path(row.path), fill(row.body, world, people))
    assert response.status_code == expected, response.text
    assert "planted_secret_name" not in response.text
    if actor == "other-tenant" and row.method == "GET":
        assert str(world.case_id) not in response.text
        assert str(world.connection_id) not in response.text
