"""Step 17 review: decided reviews, links whose support falls, stream resume and expired replies."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from cybertrace.domains.stream import service
from tests.conftest import PostgresServer
from tests.integration.api.conftest import Api
from tests.integration.api.test_review_api import Screen, code, people, screen  # noqa: F401
from tests.processes import wait_until


@pytest.mark.parametrize(
    ("review", "first", "state", "then"),
    [
        (Screen.review_finding, "accept", "ACCEPTED", "reject"),
        (Screen.review_finding, "reject", "REJECTED", "accept"),
        (Screen.review_link, "accept", "ACCEPTED", "reject"),
        (Screen.review_link, "reject", "REJECTED", "accept"),
    ],
)
def test_a_decided_item_cannot_be_decided_again(
    screen: Screen,  # noqa: F811
    review: Callable[..., httpx.Response],
    first: str,
    state: str,
    then: str,
) -> None:
    """01 section 11: PENDING or DEFERRED to ACCEPTED, REJECTED or DEFERRED."""
    assert review(screen, first).status_code == 201
    again = review(screen, then, state)
    assert again.status_code == 422, again.text
    assert code(again) == "INVALID_TRANSITION"


@pytest.mark.parametrize("review", [Screen.review_finding, Screen.review_link])
def test_a_deferred_item_can_still_be_decided(
    screen: Screen,  # noqa: F811
    review: Callable[..., httpx.Response],
) -> None:
    assert review(screen, "defer").status_code == 201
    assert review(screen, "accept", "DEFERRED").status_code == 201


def link_status(screen: Screen) -> object:  # noqa: F811
    return screen.items("/links")[0]["status"]


@pytest.mark.parametrize(
    "body",
    [
        {"decision": "reject"},
        {"decision": "correct", "corrected": {"raw_value": "91234 56780"}},
    ],
    ids=["reject", "correct"],
)
def test_an_accepted_link_does_not_outlive_its_support(
    screen: Screen,  # noqa: F811
    body: dict[str, object],
) -> None:
    assert screen.review_link("accept").status_code == 201
    path = f"/observations/{screen.world.observation_id}/reviews"
    reviewed = screen.post(path, body | {"expected_state": "PENDING"})  # type: ignore[arg-type]
    assert reviewed.status_code == 201, reviewed.text
    assert link_status(screen) == "SUPERSEDED"


def test_a_link_accepted_while_its_support_is_rejected_does_not_stay(
    screen: Screen,  # noqa: F811
    migrated_server: PostgresServer,
) -> None:
    def blocked() -> bool:
        with migrated_server.connect_as_superuser() as admin:
            found = admin.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
            ).fetchone()
        return bool(found and found[0])

    with ThreadPoolExecutor(1) as threads:
        with screen.api.admin() as accepting, accepting.transaction():
            accepting.execute(
                "UPDATE intel.link_versions SET status = 'ACCEPTED' WHERE link_id = %s",
                (screen.world.link_id,),
            )
            rejecting = threads.submit(screen.review_finding, "reject")
            wait_until(lambda: rejecting.done() or blocked())
        assert rejecting.result().status_code == 201
    assert link_status(screen) == "SUPERSEDED"


def test_an_expired_reply_is_not_listed_as_waiting(screen: Screen) -> None:  # noqa: F811
    screen.sql(
        "UPDATE chat.proposals SET expires_at = now() WHERE proposal_id = %s",
        screen.world.proposal_id,
    )
    assert screen.items("/proposals?status=NEEDS_REVIEW") == []
    assert [item["status"] for item in screen.items("/proposals?status=EXPIRED")] == ["EXPIRED"]
    assert [item["status"] for item in screen.items("/proposals")] == ["EXPIRED"]


def test_a_stream_that_sent_nothing_can_still_be_resumed(
    screen: Screen,  # noqa: F811
    api: Api,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A browser reconnects with the last id it was given. Without one, what was sent
    between the two connections is lost.
    """
    monkeypatch.setattr(service, "POLL_S", 0.01)
    path = f"/v1/cases/{screen.world.case_id}/stream"
    cookie = api.cookie(screen.token)

    def emit() -> None:
        screen.sql(
            "SELECT audit.emit(%s, 'alert', '{\"code\": \"evidence_mismatch\"}')",
            screen.world.case_id,
        )

    with api.client.stream("GET", path, headers=cookie) as response:
        first = []
        for line in response.iter_lines():
            if not line:
                break
            first.append(line)
    ids = [line[4:] for line in first if line.startswith("id: ")]
    assert ids, f"no position was given: {first}"
    emit()
    with api.client.stream("GET", path, headers=cookie | {"Last-Event-ID": ids[0]}) as response:
        received = next(line for line in response.iter_lines() if line.startswith("data: "))
    assert f'"seq":{int(ids[0]) + 1}' in received
