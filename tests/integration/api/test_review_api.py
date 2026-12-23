"""Held replies, findings, links, evidence and remarks, as the dashboard uses them."""

import hashlib
import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import uuid4

import httpx
import pytest
from cybertrace_contracts.api import LiveUpdate
from pydantic import JsonValue

from cybertrace.db.logins import Database
from tests.conftest import PostgresServer
from tests.integration.api.conftest import Api
from tests.integration.api.world import (
    DRAFT,
    MESSAGE,
    People,
    World,
    add_people,
    add_world,
    scene_of,
    send,
)
from tests.integration.dispatch.harness import FakePlatform, dispatch, forget_sends
from tests.integration.evidence import add_event

DRAFT_SHA256 = hashlib.sha256(DRAFT.encode()).hexdigest()


@pytest.fixture
def people(api_url: str, migrated_server: PostgresServer) -> People:
    api = Api(api_url, migrated_server)
    try:
        return add_people(api)
    finally:
        api.client.close()


class Screen:
    """One world, seen by the case lead."""

    def __init__(self, api: Api, people: People) -> None:
        self.api, self.people = api, people
        self.world: World = add_world(api, people)
        self.token = people.tokens["lead"]
        self.case = f"/v1/cases/{self.world.case_id}"

    def get(self, path: str, token: str | None = None) -> httpx.Response:
        return send(self.api, token or self.token, "GET", self.case + path)

    def items(self, path: str) -> list[dict[str, object]]:
        response = self.get(path)
        assert response.status_code == 200, response.text
        found: list[dict[str, object]] = response.json()["items"]
        return found

    def post(self, path: str, body: JsonValue, key: str | None = None) -> httpx.Response:
        return send(self.api, self.token, "POST", self.case + path, body, key)

    def review_reply(
        self, decision: str = "approve", changes: dict[str, JsonValue] | None = None
    ) -> httpx.Response:
        body: dict[str, JsonValue] = {
            "decision": decision,
            "expected_epoch": 1,
            "draft_sha256": DRAFT_SHA256,
        }
        return self.post(f"/proposals/{self.world.proposal_id}/reviews", body | (changes or {}))

    def review_finding(self, decision: str, state: str = "PENDING") -> httpx.Response:
        body: dict[str, JsonValue] = {"decision": decision, "expected_state": state}
        return self.post(f"/observations/{self.world.observation_id}/reviews", body)

    def review_link(self, decision: str, status: str = "PENDING") -> httpx.Response:
        body: dict[str, JsonValue] = {
            "decision": decision,
            "revision": 1,
            "expected_status": status,
            "rationale": "checked",
        }
        return self.post(f"/links/{self.world.link_id}/reviews", body)

    def sql(self, query: str, *values: object) -> list[tuple[object, ...]]:
        with self.api.admin() as admin:
            result = admin.execute(query.encode(), values)
            return result.fetchall() if result.description else []


@pytest.fixture
def screen(api: Api, people: People, migrated_server: PostgresServer) -> Screen:
    forget_sends(migrated_server)
    return Screen(api, people)


def code(response: httpx.Response) -> str:
    return str(response.json()["error"]["code"])


def activate(screen: Screen) -> None:
    screen.sql(
        "UPDATE control.engagements SET mode = 'ACTIVE', reply_allowed = true,"
        " approved_by = created_by WHERE engagement_id = %s",
        screen.world.engagement_id,
    )
    screen.sql(
        "UPDATE chat.dispatches SET status = 'CANCELED' WHERE dispatch_id = %s",
        screen.world.dispatch_id,
    )


def test_an_approved_reply_is_sent_once(screen: Screen, migrated_server: PostgresServer) -> None:
    activate(screen)
    [held] = screen.items("/proposals?status=NEEDS_REVIEW")
    assert held["draft_sha256"] == DRAFT_SHA256
    assert held["reasons"] == ["NOT_ALLOWED_AUTO_REPLY"]
    platform = FakePlatform()
    dispatch(migrated_server, platform)
    assert platform.sent == []  # Nothing leaves while it is held.
    approved = screen.review_reply()
    assert approved.status_code == 201, approved.text
    dispatch(migrated_server, platform)
    dispatch(migrated_server, platform)
    assert platform.sent == [DRAFT]
    assert screen.items("/proposals?status=NEEDS_REVIEW") == []


def test_a_rejected_reply_is_never_sent(screen: Screen, migrated_server: PostgresServer) -> None:
    activate(screen)
    assert screen.review_reply("reject").status_code == 201
    platform = FakePlatform()
    dispatch(migrated_server, platform)
    assert platform.sent == []


@pytest.mark.parametrize(
    ("setup", "changes", "status", "expected"),
    [
        ("", {"expected_epoch": 2}, 409, "EPOCH_CONFLICT"),
        ("", {"draft_sha256": "0" * 64}, 409, "STALE_PROPOSAL"),
        ("expires_at = now()", {}, 409, "STALE_PROPOSAL"),
        ("status = 'STALE'", {}, 409, "STALE_PROPOSAL"),
        ("status = 'BLOCKED'", {}, 422, "INVALID_TRANSITION"),
    ],
)
def test_a_reply_that_is_not_what_was_shown_cannot_be_decided(
    screen: Screen, setup: str, changes: dict[str, JsonValue], status: int, expected: str
) -> None:
    if setup:
        screen.sql(
            f"UPDATE chat.proposals SET {setup} WHERE proposal_id = %s",  # noqa: S608 - fixed text
            screen.world.proposal_id,
        )
    response = screen.review_reply(changes=changes)
    assert (response.status_code, code(response)) == (status, expected)


def at_once(*requests: Callable[[], httpx.Response]) -> list[int]:
    barrier = Barrier(len(requests))

    def start(request: Callable[[], httpx.Response]) -> int:
        barrier.wait()
        return request().status_code

    with ThreadPoolExecutor(len(requests)) as threads:
        return sorted(threads.map(start, requests))


@pytest.mark.parametrize(
    ("review", "table"),
    [
        (Screen.review_reply, "chat.proposal_reviews"),
        (Screen.review_finding, "intel.observation_reviews"),
        (Screen.review_link, "intel.link_reviews"),
    ],
)
def test_of_two_reviewers_one_wins(
    screen: Screen, review: Callable[[Screen, str], httpx.Response], table: str
) -> None:
    first = "approve" if table == "chat.proposal_reviews" else "accept"
    statuses = at_once(lambda: review(screen, first), lambda: review(screen, "reject"))
    assert statuses == [201, 409]
    query = f"SELECT count(*) FROM {table} WHERE case_id = %s"  # noqa: S608 - a fixed table
    assert screen.sql(query, screen.world.case_id) == [(1,)]


def test_it16_a_refused_link_accept_changes_nothing(screen: Screen) -> None:
    assert screen.review_finding("reject").status_code == 201
    refused = screen.review_link("accept")
    assert (refused.status_code, code(refused)) == (422, "INVALID_TRANSITION")
    reviews = "SELECT count(*) FROM intel.link_reviews WHERE case_id = %s"
    assert screen.sql(reviews, screen.world.case_id) == [(0,)]
    assert screen.items("/links")[0]["status"] == "PENDING"


def test_it16_an_accepted_link_has_its_review(screen: Screen) -> None:
    assert screen.review_link("accept").status_code == 201
    [link] = screen.items("/links")
    assert (link["status"], link["observation_ids"]) == (
        "ACCEPTED",
        [str(screen.world.observation_id)],
    )
    reviews = "SELECT decision FROM intel.link_reviews WHERE case_id = %s"
    assert screen.sql(reviews, screen.world.case_id) == [("accept",)]


def test_a_correction_keeps_the_source_and_replaces_the_finding(screen: Screen) -> None:
    body: dict[str, JsonValue] = {
        "decision": "correct",
        "expected_state": "PENDING",
        "corrected": {"raw_value": "91234 56780"},
    }
    path = f"/observations/{screen.world.observation_id}/reviews"
    key = str(uuid4())
    first = screen.post(path, body, key)
    assert first.status_code == 201, first.text
    assert screen.post(path, body, key).json() == first.json()
    old, new = screen.items("/observations")
    assert old["review_state"] == "SUPERSEDED"
    assert (new["review_state"], new["normalized_value"]) == ("ACCEPTED", "+919123456780")
    assert new["supersedes_id"] == old["observation_id"]
    spans = screen.get(f"/observations/{new['observation_id']}/source").json()
    assert [span["excerpt"] for span in spans] == ["98765 43210"]
    assert screen.review_finding("accept", "SUPERSEDED").status_code == 422


def test_the_same_value_in_another_case_is_shown_as_a_match(screen: Screen) -> None:
    other = add_world(screen.api, screen.people)
    path = f"/observations/{screen.world.observation_id}/cross-case-matches"
    found = screen.get(path).json()
    assert str(other.case_id) in [match["other_case_id"] for match in found]
    assert {match["strength"] for match in found} == {"exact"}


def custody(server: PostgresServer, event_id: object) -> list[tuple[object, ...]]:
    with server.connect_as_superuser(Database.EVIDENCE) as admin:
        return admin.execute(
            "SELECT actor_id, result FROM capture.custody WHERE target_id = %s", (event_id,)
        ).fetchall()


def test_turns_show_the_text_and_who_read_it_is_recorded(
    screen: Screen, migrated_server: PostgresServer
) -> None:
    [turn] = screen.items(f"/threads/{screen.world.thread_id}/turns")
    assert (turn["text"], turn["integrity_ok"]) == (MESSAGE, True)
    reader = f"user:{screen.people.users['lead'].user_id}"
    assert (reader, "ok") in custody(migrated_server, screen.world.event_id)


@pytest.mark.parametrize("reader", ["lead", "viewer"])
def test_text_that_changed_since_it_arrived_is_not_shown(screen: Screen, reader: str) -> None:
    screen.sql(
        "UPDATE work.inbox SET text_sha256 = sha256('other') WHERE event_id = %s",
        screen.world.event_id,
    )
    response = screen.get(f"/events/{screen.world.event_id}", screen.people.tokens[reader])
    assert response.status_code == 200, response.text
    event = response.json()
    assert (event["text"], event["integrity_ok"]) == (None, False)
    alerts = "SELECT payload->>'code' FROM audit.ui_events WHERE case_id = %s"
    assert ("evidence_mismatch",) in screen.sql(alerts, screen.world.case_id)


def test_the_receipt_is_downloaded_exactly_as_received(screen: Screen) -> None:
    event = screen.get(f"/events/{screen.world.event_id}").json()
    response = screen.get(f"/receipts/{event['receipt_id']}/raw")
    assert response.content == str(screen.world.event_id).encode()
    assert response.headers["content-disposition"].startswith("attachment;")
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_a_receipt_that_also_holds_another_event_is_refused(
    screen: Screen, migrated_server: PostgresServer
) -> None:
    """One delivery can hold messages of several cases. Then nobody gets the raw bytes."""
    other = add_world(screen.api, screen.people)
    elsewhere = replace(
        scene_of(screen.api, screen.people, screen.world),
        case_id=other.case_id,
        route_id=other.route_id,
        engagement_id=other.engagement_id,
    )
    stranger = add_event(elsewhere, "not this case")
    with migrated_server.connect_as_superuser(Database.EVIDENCE) as admin:
        admin.execute("DELETE FROM transport.outbox WHERE event_id = %s", (stranger,))
        admin.execute(
            "INSERT INTO capture.receipt_events (receipt_id, element_path, event_id, tenant_id,"
            " provider, connection_id, element_sha256, same_bytes)"
            " SELECT %s, 'second', event_id, tenant_id, provider, connection_id,"
            " element_sha256, true FROM capture.events WHERE event_id = %s",
            (screen.world.receipt_id, stranger),
        )
    assert screen.get(f"/receipts/{screen.world.receipt_id}/raw").status_code == 404
    refusals = custody(migrated_server, screen.world.receipt_id)
    assert (f"user:{screen.people.users['lead'].user_id}", "denied") in refusals


def test_a_remark_is_stored_about_something_in_the_case(screen: Screen) -> None:
    target = str(screen.world.observation_id)
    body: dict[str, JsonValue] = {
        "target_kind": "observation",
        "target_id": target,
        "body": "Ask again.",
    }
    assert screen.post("/remarks", body).status_code == 201
    assert screen.post("/remarks", body | {"target_id": str(uuid4())}).status_code == 404
    [remark] = screen.items(f"/remarks?target_id={target}")
    assert remark["body"] == "Ask again."


def test_jobs_and_the_audit_trail_hold_no_message_text(screen: Screen) -> None:
    screen.review_finding("accept")
    actions = [entry["action"] for entry in screen.items("/audit")]
    assert "observation.review" in actions
    assert screen.items("/jobs") == []
    assert MESSAGE not in json.dumps(screen.items("/audit"))


def test_every_live_update_fits_the_contract(
    screen: Screen, migrated_server: PostgresServer
) -> None:
    activate(screen)
    screen.review_reply()
    screen.review_finding("accept")
    screen.review_link("accept")
    dispatch(migrated_server, FakePlatform())
    rows = screen.sql(
        "SELECT case_id::text, seq, at, event_type, payload FROM audit.ui_events ORDER BY 1, 2"
    )
    for case_id, seq, at, event_type, payload in rows:
        LiveUpdate.model_validate_json(
            json.dumps(
                {
                    "schema_version": "1",
                    "case_id": case_id,
                    "seq": seq,
                    "at": str(at.isoformat()),  # type: ignore[attr-defined]
                    "event_type": event_type,
                    "payload": payload,
                }
            )
        )
    kinds = {row[3] for row in rows if row[0] == str(screen.world.case_id)}
    assert kinds >= {
        "proposal.updated",
        "observation.reviewed",
        "link.reviewed",
        "dispatch.updated",
    }
