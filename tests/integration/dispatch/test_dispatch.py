"""The send sequence, its limits, and what an unclear or late outcome leaves behind."""

import asyncio
from collections.abc import Mapping
from datetime import timedelta

import pytest

from cybertrace.connectors.base import SendResult
from cybertrace.db.logins import Database
from cybertrace.dispatcher import repo
from cybertrace.dispatcher.service import Dispatcher
from cybertrace.domains.conversations import policy
from cybertrace.reconciler.__main__ import reconcile
from tests.conftest import PostgresServer
from tests.integration.dispatch.harness import (
    Behaviour,
    FakeConnectors,
    FakePlatform,
    accept,
    attempts,
    change,
    dispatch,
    dispatcher_of,
    held,
    proposals,
    propose,
    proposed_scene,
    sends,
)
from tests.integration.evidence import add_event, relay_all, with_engines
from tests.integration.worker.harness import (
    ScriptedModel,
    drain,
    real_steps,
    reply,
    rows,
)
from tests.processes import environment, running, wait_until

pytestmark = pytest.mark.usefixtures("auto_send")


def run_reconciler(server: PostgresServer) -> None:
    async def work(engines: Mapping) -> None:  # type: ignore[type-arg]
        await reconcile(engines[Database.CASE])

    with_engines(server, "reconciler", work)


def test_an_allowed_reply_is_sent_once_and_recorded(migrated_server: PostgresServer) -> None:
    scene = proposed_scene(migrated_server)
    platform = FakePlatform()
    assert dispatch(migrated_server, platform) == 1
    assert dispatch(migrated_server, platform) == 0
    assert platform.sent == ["Go on."]
    assert sends(scene) == [("ACCEPTED", None)]
    assert attempts(scene) == [("accepted", None, True)]
    relay_all(migrated_server)
    turns = rows(
        scene,
        "SELECT direction, origin FROM chat.turns WHERE case_id = %s ORDER BY seq",
    )
    assert turns == [("inbound", "simulation"), ("outbound", "bot")]


def test_the_next_reply_sees_what_was_sent(migrated_server: PostgresServer) -> None:
    scene = proposed_scene(migrated_server)
    dispatch(migrated_server, FakePlatform())
    relay_all(migrated_server)
    model = ScriptedModel(reply("wait"))
    add_event(scene, "and then?")
    relay_all(migrated_server)
    drain(migrated_server, real_steps(model))
    assert "Go on." in model.calls[0].messages[1].content


async def refused() -> SendResult:
    return SendResult("failed", b"", http_status=400, error_code="REFUSED")


def test_a_clear_refusal_is_failed_without_a_hold(migrated_server: PostgresServer) -> None:
    scene = proposed_scene(migrated_server)
    dispatch(migrated_server, FakePlatform(refused))
    assert sends(scene) == [("FAILED", None)]
    assert not held(scene)


async def dropped() -> SendResult:
    raise ConnectionResetError("accepted, but the answer never came")


def test_it3_a_lost_answer_is_unknown_and_never_sent_again(
    migrated_server: PostgresServer,
) -> None:
    scene = proposed_scene(migrated_server)
    platform = FakePlatform(dropped)
    dispatch(migrated_server, platform)
    dispatch(migrated_server, platform)
    assert sends(scene) == [("UNKNOWN", None)]
    assert attempts(scene) == [("unknown", "SEND_ERROR", True)]
    assert held(scene)
    assert len(platform.sent) == 1
    model = ScriptedModel(reply("draft", "Hello?"))
    add_event(scene, "are you there")
    relay_all(migrated_server)
    drain(migrated_server, real_steps(model))
    assert model.calls == []  # A held thread gets no new reply.


def test_it2_a_late_result_is_only_an_attempt(migrated_server: PostgresServer) -> None:
    scene = proposed_scene(migrated_server)

    async def overtaken() -> SendResult:
        """While the call runs, the lease expires and the reconciler takes over."""
        change(
            scene,
            "UPDATE chat.dispatches SET lease_until = now() - interval '1 minute'"
            " WHERE case_id = %s",
        )
        await asyncio.to_thread(run_reconciler, migrated_server)
        return await accept()

    dispatch(migrated_server, FakePlatform(overtaken))
    assert sends(scene) == [("UNKNOWN", "lease expired during submission")]
    assert attempts(scene) == [("accepted", None, True)]
    assert held(scene)


def test_no_call_is_made_that_could_outlive_the_lease(migrated_server: PostgresServer) -> None:
    scene = proposed_scene(migrated_server)
    platform = FakePlatform()

    async def work(engines: Mapping) -> None:  # type: ignore[type-arg]
        await dispatcher_of(engines, platform, timedelta(seconds=5), 10).run_once()

    with_engines(migrated_server, "dispatcher", work)
    assert platform.sent == []
    assert sends(scene) == [("FAILED", None)]


def test_it7_a_message_not_yet_relayed_makes_the_reply_wait_and_then_go_stale(
    migrated_server: PostgresServer,
) -> None:
    scene = proposed_scene(migrated_server)
    add_event(scene, "wait, one more thing")  # In evidence_db only.
    platform = FakePlatform()
    dispatch(migrated_server, platform)
    assert sends(scene) == [("QUEUED", "EVIDENCE_NOT_IN_CASE_DB")]
    relay_all(migrated_server)
    drain(migrated_server, real_steps(ScriptedModel(reply("draft", "Which thing?", [2]))))

    def first_reply_canceled() -> bool:
        dispatch(migrated_server, platform)
        return sends(scene)[0] == ("CANCELED", "UNSEEN_EVENT")

    wait_until(first_reply_canceled)  # A waiting send is looked at again after two seconds.
    assert platform.sent == ["Which thing?"]
    assert proposals(scene) == ["STALE", "ALLOWED"]


def test_an_unseen_message_stops_the_reply_and_asks_for_another(
    migrated_server: PostgresServer,
) -> None:
    scene = proposed_scene(migrated_server)
    add_event(scene, "one more thing")
    relay_all(migrated_server)
    forget = "UPDATE work.jobs SET status = 'COMPLETE' WHERE case_id = %s AND status = 'QUEUED'"
    change(scene, forget)  # As if the new message had asked for no reply of its own.
    platform = FakePlatform()
    dispatch(migrated_server, platform)
    assert platform.sent == []
    assert sends(scene) == [("CANCELED", "UNSEEN_EVENT")]
    drain(migrated_server, real_steps(ScriptedModel(reply("draft", "Which thing?", [2]))))
    dispatch(migrated_server, platform)
    assert platform.sent == ["Which thing?"]


@pytest.mark.parametrize(
    ("statement", "reason"),
    [
        ("UPDATE control.engagements SET epoch = epoch + 1 WHERE case_id = %s", "EPOCH_CHANGED"),
        ("UPDATE chat.threads SET automation_hold = true WHERE case_id = %s", "THREAD_HELD"),
        ("UPDATE chat.proposals SET expires_at = now() WHERE case_id = %s", "EXPIRED"),
        (
            "UPDATE control.engagements SET allowed_actions = '{}' WHERE case_id = %s",
            "NOT_ALLOWED",
        ),
        (
            "UPDATE channel.connections SET auth_state = 'DISCONNECTED' WHERE connection_id IN"
            " (SELECT connection_id FROM chat.threads WHERE case_id = %s)",
            "DISCONNECTED",
        ),
    ],
)
def test_the_gate_cancels_with_its_reason(
    migrated_server: PostgresServer, statement: str, reason: str
) -> None:
    scene = proposed_scene(migrated_server)
    change(scene, statement)
    platform = FakePlatform()
    dispatch(migrated_server, platform)
    assert platform.sent == []
    assert sends(scene) == [("CANCELED", reason)]


def test_a_person_may_approve_what_the_engagement_does_not(
    migrated_server: PostgresServer,
) -> None:
    scene = proposed_scene(migrated_server)
    change(scene, "UPDATE control.engagements SET allowed_actions = '{}' WHERE case_id = %s")
    change(
        scene,
        "INSERT INTO chat.proposal_reviews (review_id, case_id, proposal_id, reviewer_id,"
        " decision, draft_sha256, epoch, timeline_version, idempotency_key, request_sha256)"
        " SELECT gen_random_uuid(), p.case_id, p.proposal_id, e.created_by, 'approve',"
        " p.draft_sha256, p.epoch, p.based_on_timeline_version, p.proposal_id::text, 'x'"
        " FROM chat.proposals p JOIN control.engagements e USING (engagement_id)"
        " WHERE p.case_id = %s",
    )
    platform = FakePlatform()
    dispatch(migrated_server, platform)
    assert platform.sent == ["Go on."]


@pytest.mark.parametrize("behaviour", [accept, dropped])
def test_sends_that_may_have_happened_count_toward_the_limit(
    migrated_server: PostgresServer, behaviour: Behaviour
) -> None:
    scene = proposed_scene(migrated_server)
    change(scene, "UPDATE control.engagements SET max_sends_per_hour = 1 WHERE case_id = %s")
    platform = FakePlatform(behaviour)
    dispatch(migrated_server, platform)
    change(scene, "UPDATE chat.threads SET automation_hold = false WHERE case_id = %s")
    propose(migrated_server, scene, "again")
    dispatch(migrated_server, platform)
    assert len(platform.sent) == 1
    assert sends(scene)[1] == ("QUEUED", "RATE_LIMITED")


@pytest.mark.parametrize("ending", ["TERMINATED", "EXPIRED"])
def test_an_ended_engagement_stops_what_has_not_left(
    migrated_server: PostgresServer, ending: str
) -> None:
    scene = proposed_scene(migrated_server, "open the door")
    change(scene, "UPDATE chat.proposals SET status = 'NEEDS_REVIEW' WHERE case_id = %s")
    if ending == "TERMINATED":
        change(scene, "UPDATE control.engagements SET mode = 'TERMINATED' WHERE case_id = %s")
    else:
        change(scene, "UPDATE control.engagements SET expires_at = now() WHERE case_id = %s")
        run_reconciler(migrated_server)
    assert proposals(scene) == ["STALE"]
    mode = rows(scene, "SELECT mode FROM control.engagements WHERE case_id = %s")
    assert mode == [(ending,)]


def test_withdrawing_consent_stops_the_waiting_reply(migrated_server: PostgresServer) -> None:
    scene = proposed_scene(migrated_server)
    with scene.case_db() as admin:
        admin.execute(
            "SELECT set_config('app.user_id', %s, false), set_config('app.case_id', %s, false)",
            (str(scene.user_id), str(scene.case_id)),
        )
        admin.execute(
            "SELECT * FROM control.revoke_consent(%s, 'asked to stop')", (scene.participant_id,)
        )
    platform = FakePlatform()
    dispatch(migrated_server, platform)
    assert platform.sent == []
    assert proposals(scene) == ["STALE"]


def test_one_broken_send_does_not_stop_the_others(migrated_server: PostgresServer) -> None:
    broken, fine = proposed_scene(migrated_server, "first"), proposed_scene(migrated_server, "next")

    class Choosy(FakeConnectors):
        def open(  # type: ignore[override]
            self, provider: str, secret_ref: str | None, account_ref: str
        ) -> FakePlatform:
            if not self.failed:
                self.failed = True
                raise ValueError("a connector that cannot be built")
            return self.platform

        failed = False

    platform = FakePlatform()

    async def work(engines: Mapping) -> None:  # type: ignore[type-arg]
        await Dispatcher(engines, Choosy(platform)).run_once()

    with_engines(migrated_server, "dispatcher", work)
    assert platform.sent == ["next"]
    assert sends(broken) == []
    assert sends(fine) == [("ACCEPTED", None)]


def test_a_stop_after_the_intent_leaves_one_record_and_one_send(
    migrated_server: PostgresServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = proposed_scene(migrated_server)

    async def stopped(*arguments: object) -> None:
        raise RuntimeError("the process stopped here")

    platform = FakePlatform()
    with monkeypatch.context() as patch:
        patch.setattr(repo, "start_submission", stopped)
        dispatch(migrated_server, platform)
    assert platform.sent == []
    dispatch(migrated_server, platform)
    assert platform.sent == ["Go on."]
    with scene.evidence_db() as admin:
        intents = admin.execute(
            "SELECT event_id FROM capture.events WHERE case_id = %s AND kind = 'outbound_intent'",
            (scene.case_id,),
        ).fetchall()
    linked = rows(scene, "SELECT intent_event_id FROM chat.dispatches WHERE case_id = %s")
    assert intents == linked


def test_the_reconciler_process_ends_an_expired_engagement(
    migrated_server: PostgresServer,
) -> None:
    scene = proposed_scene(migrated_server)
    change(scene, "UPDATE control.engagements SET expires_at = now() WHERE case_id = %s")
    with running(environment(migrated_server), "cybertrace.reconciler"):
        query = "SELECT mode FROM control.engagements WHERE case_id = %s"
        wait_until(lambda: rows(scene, query) == [("EXPIRED",)])


def test_a_reply_that_was_allowed_is_not_sent_once_automatic_sending_is_off(
    migrated_server: PostgresServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = proposed_scene(migrated_server)
    assert proposals(scene) == ["ALLOWED"]
    monkeypatch.setattr(policy, "AUTO_SEND", False)
    platform = FakePlatform()
    dispatch(migrated_server, platform)
    assert platform.sent == []
