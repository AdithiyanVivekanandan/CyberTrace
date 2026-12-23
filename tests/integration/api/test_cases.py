"""What the case, engagement and connection endpoints do for a caller who is allowed to use them."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import httpx
import pytest
from cybertrace_contracts.api import LiveUpdate
from pydantic import JsonValue

from tests.conftest import PostgresServer
from tests.integration.api.conftest import Api
from tests.integration.api.test_requests import check_error
from tests.integration.api.world import People, World, add_connection, add_people, add_world, send

Body = dict[str, JsonValue]
LEAD: Body = {"kind": "phone", "value": "98765 43210"}


def in_days(days: float) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


@pytest.fixture(scope="module")
def people(api_url: str, migrated_server: PostgresServer) -> People:
    api = Api(api_url, migrated_server)
    try:
        return add_people(api)
    finally:
        api.client.close()


@pytest.fixture
def world(api: Api, people: People) -> World:
    return add_world(api, people)


@pytest.fixture
def lead(people: People) -> str:
    return people.tokens["lead"]


def command(
    api: Api, token: str, world: World, name: str, epoch: int, key: str | None = None
) -> httpx.Response:
    path = world.path("/v1/cases/{case_id}/engagements/{engagement_id}/commands")
    return send(api, token, "POST", path, {"command": name, "expected_epoch": epoch}, key)


def engagement(world: World, **changes: JsonValue) -> Body:
    return {
        "participant_id": str(world.participant_id),
        "connection_id": str(world.connection_id),
        "objective": "test",
        "expires_at": in_days(1),
        **changes,
    }


def journal(api: Api, world: World) -> list[str]:
    with api.admin() as admin:
        rows = admin.execute(
            "SELECT action FROM audit.journal WHERE case_id = %s ORDER BY entry_id",
            (world.case_id,),
        )
        return [row[0] for row in rows]


def live_updates(api: Api, world: World) -> list[JsonValue]:
    """The payloads in the live feed, after checking each against the frontend's contract."""
    with api.admin() as admin:
        rows = admin.execute(
            "SELECT seq, event_type, payload, at FROM audit.ui_events WHERE case_id = %s"
            " ORDER BY seq",
            (world.case_id,),
        ).fetchall()
    for seq, event_type, payload, at in rows:
        update = {"schema_version": "1", "case_id": str(world.case_id), "seq": seq}
        update |= {"event_type": event_type, "payload": payload, "at": at.isoformat()}
        LiveUpdate.model_validate_json(json.dumps(update))
    return [row[2] for row in rows]


def test_a_case_from_start_to_consent_withdrawal(api: Api, people: People, lead: str) -> None:
    """Everything through the API, the way the dashboard does it."""
    supervisor = people.tokens["supervisor"]
    account: Body = {"provider": "simulated", "label": "Shop", "receive_mode": "fixture"}
    account["account_ref"] = str(uuid4())
    connection = send(api, supervisor, "POST", "/v1/connections", account).json()
    assert (connection["environment"], connection["auth_state"]) == ("simulated", "SIMULATED")
    new: Body = {"case_ref": str(uuid4()), "title": "கடை புகார்", "workspace": "simulation"}
    case = send(api, lead, "POST", "/v1/cases", new).json()
    assert (case["title"], case["my_role"], case["category"]) == (
        "கடை புகார்",
        "lead",
        "undetermined",
    )
    base = f"/v1/cases/{case['case_id']}"
    assert send(api, lead, "GET", base).json() == case
    member: Body = {"email": people.users["non-member"].email.upper(), "role": "viewer"}
    assert send(api, lead, "POST", base + "/members", member).json()["role"] == "viewer"
    assert send(api, people.tokens["non-member"], "GET", base).json()["my_role"] == "viewer"
    created = send(api, lead, "POST", base + "/leads", LEAD).json()
    assert send(api, lead, "GET", base + "/leads").json() == {
        "items": [created],
        "next_offset": None,
    }
    consent: Body = {"label": "A", "consent_ref": "FORM-1", "consent_at": in_days(-1)}
    participant = send(api, lead, "POST", base + "/participants", consent).json()
    scope: Body = {
        "participant_id": participant["participant_id"],
        "connection_id": connection["connection_id"],
        "objective": "Ask for payment details",
        "expires_at": in_days(1),
        "allowed_actions": ["auto_reply"],
    }
    made = send(api, lead, "POST", base + "/engagements", scope).json()
    assert (made["mode"], made["epoch"], made["reply_allowed"]) == ("PENDING", 1, False)
    engagement_path = f"{base}/engagements/{made['engagement_id']}"
    approve: Body = {"command": "approve", "expected_epoch": 1}
    assert send(api, lead, "POST", engagement_path + "/commands", approve).json() == {
        "engagement_id": made["engagement_id"],
        "mode": "ACTIVE",
        "epoch": 2,
    }
    route = send(
        api, lead, "POST", engagement_path + "/routes", {"provider_thread_ref": "t"}
    ).json()
    assert route["status"] == "active"
    revoke = f"{base}/participants/{participant['participant_id']}/consent-revocations"
    assert send(api, lead, "POST", revoke, {"reason": "asked"}).json() == {
        "participant_id": participant["participant_id"],
        "ended_engagements": [
            {"engagement_id": made["engagement_id"], "mode": "TERMINATED", "epoch": 3}
        ],
    }
    with api.admin() as admin:
        routes = admin.execute(
            "SELECT status FROM control.thread_routes WHERE route_id = %s", (route["route_id"],)
        )
        assert routes.fetchall() == [("revoked",)]
    world = World(UUID(case["case_id"]), *(uuid4() for _ in range(5)))
    assert journal(api, world) == [
        "case.create",
        "membership.grant",
        "lead.create",
        "participant.create",
        "engagement.create",
        "engagement.approve",
        "route.create",
        "participant.revoke_consent",
    ]
    assert [(item["mode"], item["epoch"]) for item in live_updates(api, world)] == [  # type: ignore[index, call-overload]
        ("PENDING", 1),
        ("ACTIVE", 2),
        ("TERMINATED", 3),
    ]


def test_commands_return_the_new_mode_and_epoch(api: Api, lead: str, world: World) -> None:
    steps = [("approve", "ACTIVE"), ("pause", "PAUSED"), ("takeover", "MANUAL")]
    steps += [("resume", "ACTIVE"), ("terminate", "TERMINATED")]
    for epoch, (name, mode) in enumerate(steps, start=1):
        body = command(api, lead, world, name, epoch).json()
        assert (body["mode"], body["epoch"]) == (mode, epoch + 1)
    check_error(command(api, lead, world, "resume", 6), 422, "INVALID_TRANSITION")


def test_a_wrong_epoch_changes_nothing(api: Api, lead: str, world: World) -> None:
    for epoch in (2, 2_147_483_647):
        check_error(command(api, lead, world, "approve", epoch), 409, "EPOCH_CONFLICT")
    assert command(api, lead, world, "approve", 1).status_code == 200
    check_error(command(api, lead, world, "terminate", 1), 409, "EPOCH_CONFLICT")


def test_a_repeated_command_returns_the_first_result(api: Api, lead: str, world: World) -> None:
    first = command(api, lead, world, "approve", 1, key="k")
    assert command(api, lead, world, "takeover", 2).json()["mode"] == "MANUAL"
    repeated = command(api, lead, world, "approve", 1, key="k")
    assert (repeated.status_code, repeated.json()) == (200, first.json())
    check_error(command(api, lead, world, "pause", 3, key="k"), 409, "IDEMPOTENCY_MISMATCH")
    assert journal(api, world).count("engagement.approve") == 1


def test_two_users_may_use_the_same_command_key(api: Api, people: People, world: World) -> None:
    assert command(api, people.tokens["lead"], world, "approve", 1, key="same").status_code == 200
    second = command(api, people.tokens["member"], world, "pause", 2, key="same")
    assert second.json()["mode"] == "PAUSED"


@pytest.mark.parametrize(
    ("change", "code"),
    [("revoked_at = now()", "NOT_A_MEMBER"), ("role = 'viewer'", "FORBIDDEN")],
)
def test_a_repeat_is_refused_after_access_is_gone(
    api: Api, people: People, world: World, change: str, code: str
) -> None:
    path = world.path("/v1/cases/{case_id}/leads")
    member, key = people.tokens["member"], str(uuid4())
    assert send(api, member, "POST", path, LEAD, key=key).status_code == 201
    with api.admin() as admin:
        admin.execute(
            f"UPDATE control.case_members SET {change} WHERE case_id = %s AND user_id = %s",  # noqa: S608 - fixed text
            (world.case_id, people.users["member"].user_id),
        )
    check_error(send(api, member, "POST", path, LEAD, key=key), 403, code)


def test_two_commands_at_once_apply_once(api: Api, lead: str, world: World) -> None:
    barrier = Barrier(2)

    def approve(_: int) -> httpx.Response:
        barrier.wait(timeout=20)
        return command(api, lead, world, "approve", 1)

    with ThreadPoolExecutor(2) as pool:
        statuses = sorted(answer.status_code for answer in pool.map(approve, range(2)))
    assert statuses == [200, 409]


def test_a_route_waits_for_a_termination(api: Api, lead: str, world: World) -> None:
    """The termination holds the lock first, so the route must see the ended engagement."""
    path = world.path("/v1/cases/{case_id}/engagements/{engagement_id}/routes")
    with ThreadPoolExecutor(1) as pool, api.admin() as admin, api.admin() as watcher:
        with admin.transaction():
            admin.execute("SELECT control.engagement_lock(%s)", (world.engagement_id,))
            waiting = pool.submit(send, api, lead, "POST", path, {"provider_thread_ref": "late"})
            while not watcher.execute(
                "SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
            ).fetchall():
                assert not waiting.done()
            admin.execute(
                "UPDATE control.engagements SET mode = 'TERMINATED' WHERE engagement_id = %s",
                (world.engagement_id,),
            )
        check_error(waiting.result(timeout=20), 422, "INVALID_TRANSITION")


def test_one_thread_has_one_active_route(api: Api, lead: str, world: World) -> None:
    path = world.path("/v1/cases/{case_id}/engagements/{engagement_id}/routes")
    body: JsonValue = {"provider_thread_ref": "thread"}
    assert send(api, lead, "POST", path, body).status_code == 201
    check_error(send(api, lead, "POST", path, body), 409, "CONFLICT")


def test_ids_of_another_case_do_not_exist(
    api: Api, people: People, lead: str, world: World
) -> None:
    other = add_world(api, people)
    base = world.path("/v1/cases/{case_id}")
    foreign = str(other.participant_id)
    revoke = f"{base}/participants/{foreign}/consent-revocations"
    check_error(send(api, lead, "POST", revoke, {"reason": "x"}), 404, "NOT_FOUND")
    commands = f"{base}/engagements/{other.engagement_id}/commands"
    body: JsonValue = {"command": "approve", "expected_epoch": 1}
    check_error(send(api, lead, "POST", commands, body), 404, "NOT_FOUND")
    routes = f"{base}/engagements/{other.engagement_id}/routes"
    check_error(send(api, lead, "POST", routes, {"provider_thread_ref": "x"}), 404, "NOT_FOUND")
    scope = engagement(world, participant_id=foreign)
    check_error(send(api, lead, "POST", base + "/engagements", scope), 404, "NOT_FOUND")


def test_an_engagement_that_could_never_run_is_refused(
    api: Api, people: People, lead: str, world: World
) -> None:
    path = world.path("/v1/cases/{case_id}/engagements")
    with api.admin() as admin:
        telegram = add_connection(admin, people.tenant_id, "telegram")
    real = send(api, lead, "POST", path, engagement(world, connection_id=str(telegram)))
    check_error(real, 422, "INVALID_TRANSITION")
    unknown = send(api, lead, "POST", path, engagement(world, connection_id=str(uuid4())))
    check_error(unknown, 404, "NOT_FOUND")
    revoke = world.path("/v1/cases/{case_id}/participants/{participant_id}/consent-revocations")
    assert send(api, lead, "POST", revoke, {"reason": "x"}).status_code == 200
    check_error(send(api, lead, "POST", path, engagement(world)), 422, "INVALID_TRANSITION")


def test_no_engagement_on_a_disconnected_account(
    api: Api, people: People, lead: str, world: World
) -> None:
    disconnect = world.path("/v1/connections/{connection_id}/disconnect")
    answer = send(api, people.tokens["supervisor"], "POST", disconnect)
    assert answer.json()["auth_state"] == "DISCONNECTED"
    path = world.path("/v1/cases/{case_id}/engagements")
    check_error(send(api, lead, "POST", path, engagement(world)), 422, "INVALID_TRANSITION")


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/v1/cases", {"case_ref": "x", "title": " "}),
        ("/v1/cases", {"case_ref": "x", "title": "x", "category": "other"}),
        ("/v1/cases", {"case_ref": "x", "title": "x" * 201}),
        ("/v1/cases", {"case_ref": "x", "title": "x", "my_role": "lead"}),
        ("/v1/cases", {"case_ref": "x\u0000", "title": "x"}),
        ("/v1/cases/{case_id}/leads", {"kind": "phone", "value": "x", "origin": "historical"}),
        ("/v1/cases/{case_id}/leads", {"kind": "phone", "value": "x" * 2_049}),
        (
            "/v1/cases/{case_id}/participants",
            {"label": "x", "consent_ref": "x", "consent_at": in_days(1)},
        ),
        (
            "/v1/cases/{case_id}/participants",
            {"label": "x", "consent_ref": "x", "consent_at": "2026-12-01T00:00:00"},
        ),
        ("/v1/cases/{case_id}/participants", {"label": "x", "consent_at": in_days(-1)}),
    ],
)
def test_invalid_values(api: Api, lead: str, world: World, path: str, body: Body) -> None:
    check_error(send(api, lead, "POST", world.path(path), body), 422, "VALIDATION_FAILED")


@pytest.mark.parametrize(
    "changes",
    [
        {"expires_at": in_days(-1)},
        {"expires_at": in_days(91)},
        {"allowed_actions": ["auto_reply", "auto_reply"]},
        {"allowed_actions": ["send_money"]},
        {"max_sends_per_hour": 121},
        {"mode": "ACTIVE"},
    ],
)
def test_invalid_engagements(api: Api, lead: str, world: World, changes: Body) -> None:
    path = world.path("/v1/cases/{case_id}/engagements")
    answer = send(api, lead, "POST", path, engagement(world, **changes))
    check_error(answer, 422, "VALIDATION_FAILED")


def test_a_lead_cannot_step_down_or_add_a_stranger(
    api: Api, people: People, lead: str, world: World
) -> None:
    path = world.path("/v1/cases/{case_id}/members")
    myself: JsonValue = {"email": people.users["lead"].email, "role": "viewer"}
    check_error(send(api, lead, "POST", path, myself), 422, "INVALID_TRANSITION")
    unknown = send(api, lead, "POST", path, {"email": "nobody@example.com", "role": "viewer"})
    elsewhere: Body = {"email": people.users["other-tenant"].email, "role": "viewer"}
    foreign = send(api, lead, "POST", path, elsewhere)
    check_error(foreign, 404, "NOT_FOUND")
    assert foreign.json() == unknown.json()  # Nobody learns who has an account elsewhere.


def test_lists_come_in_pages(api: Api, lead: str, world: World) -> None:
    path = world.path("/v1/cases/{case_id}/leads")
    for number in range(3):
        send(api, lead, "POST", path, LEAD | {"value": str(number)})
    first = send(api, lead, "GET", path + "?limit=2").json()
    second = send(api, lead, "GET", path + f"?limit=2&offset={first['next_offset']}").json()
    assert [item["value"] for item in first["items"] + second["items"]] == ["0", "1", "2"]
    assert second["next_offset"] is None
    for query in ("limit=0", "limit=101", "offset=-1", "limit=x"):
        check_error(send(api, lead, "GET", f"{path}?{query}"), 422, "VALIDATION_FAILED")


def test_no_connection_answer_mentions_a_secret(api: Api, people: People) -> None:
    supervisor = people.tokens["supervisor"]
    body: Body = {
        "provider": "telegram",
        "label": "Test bot",
        "account_ref": str(uuid4()),
        "receive_mode": "webhook",
        "secret_ref": "planted_secret_name",
    }
    created = send(api, supervisor, "POST", "/v1/connections", body)
    assert (created.status_code, created.json()["auth_state"]) == (201, "PENDING_APPROVAL")
    path = f"/v1/connections/{created.json()['connection_id']}"
    with api.admin() as admin:
        admin.execute("UPDATE channel.connections SET last_error = 'planted_secret_name'")
    answers = [
        created,
        send(api, supervisor, "POST", path + "/disconnect"),
        send(api, supervisor, "POST", path + "/verify"),
        send(api, supervisor, "GET", "/v1/connections"),
        send(api, supervisor, "POST", "/v1/connections", body),
    ]
    assert [answer.status_code for answer in answers] == [201, 200, 200, 200, 409]
    assert not [answer for answer in answers if "secret" in answer.text]
    assert answers[2].json()["auth_state"] == "PENDING_APPROVAL"
    assert answers[2].json()["verified_live_at"] is None


@pytest.mark.parametrize(
    "changes",
    [{"receive_mode": "browser"}, {"provider": "sms"}, {"secret_ref": "123456:ABC-real-token"}],
)
def test_invalid_connections(api: Api, people: People, changes: Body) -> None:
    body: Body = {
        "provider": "telegram",
        "label": "x",
        "account_ref": "x",
        "receive_mode": "webhook",
    }
    answer = send(api, people.tokens["supervisor"], "POST", "/v1/connections", body | changes)
    check_error(answer, 422, "VALIDATION_FAILED")
    assert "real-token" not in answer.text
