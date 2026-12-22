import json
import signal
from collections.abc import Awaitable, Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import psycopg
import pytest
from cybertrace_contracts.registry import CONTRACTS
from sqlalchemy.ext.asyncio import AsyncEngine

from cybertrace.db.logins import LOGINS, Database
from cybertrace.relay.service import Relay
from tests.conftest import PostgresServer, connect_login
from tests.integration.evidence import add_event, job_types, relay_all, with_engines
from tests.integration.scene import Scene, add_scene
from tests.processes import environment, running, wait_until


@pytest.fixture
def scene(migrated_server: PostgresServer) -> Scene:
    return add_scene(migrated_server)


def outbox(scene: Scene, event_id: UUID) -> tuple[str, int, str | None]:
    with scene.evidence_db() as admin:
        row = admin.execute(
            "SELECT state, attempts, last_error FROM transport.outbox WHERE event_id = %s",
            (event_id,),
        ).fetchone()
    assert row
    return (row[0], row[1], row[2])


def case_rows(scene: Scene) -> dict[str, int]:
    queries = {
        "inbox": "SELECT count(*) FROM work.inbox WHERE case_id = %s",
        "threads": "SELECT count(*) FROM chat.threads WHERE case_id = %s",
        "turns": "SELECT count(*) FROM chat.turns WHERE case_id = %s",
        "jobs": "SELECT count(*) FROM work.jobs WHERE case_id = %s",
        "journal": "SELECT count(*) FROM audit.journal WHERE case_id = %s",
        "captured": "SELECT count(*) FROM audit.ui_events WHERE case_id = %s"
        " AND event_type = 'message.captured'",
    }
    counted = {}
    with scene.case_db() as admin:
        for name, query in queries.items():
            row = admin.execute(query.encode(), (scene.case_id,)).fetchone()
            assert row
            counted[name] = row[0]
    return counted


def alerts(scene: Scene) -> list[str]:
    with scene.case_db() as admin:
        rows = admin.execute(
            "SELECT payload ->> 'code' FROM audit.ui_events"
            " WHERE case_id = %s AND event_type = 'alert' ORDER BY seq",
            (scene.case_id,),
        ).fetchall()
    return [row[0] for row in rows]


def one_of_each(messages: int) -> dict[str, int]:
    names = ("inbox", "threads", "turns", "jobs", "journal", "captured")
    return dict.fromkeys(names, messages) | {"threads": 1}


def test_messages_become_turns_and_jobs(scene: Scene) -> None:
    events = [add_event(scene, text) for text in ("one", "two", None)]
    relay_all(scene.server)
    relay_all(scene.server)
    with scene.case_db() as admin:
        turns = admin.execute(
            "SELECT t.event_id, t.seq, t.origin, a.kind, a.provider_account_ref,"
            " t.text_sha256 = i.text_sha256, i.kind"
            " FROM chat.turns t JOIN work.inbox i USING (event_id)"
            " JOIN chat.accounts a ON a.account_id = t.author_account_id"
            " WHERE t.case_id = %s ORDER BY t.seq",
            (scene.case_id,),
        ).fetchall()
        updates = admin.execute(
            "SELECT case_id, seq, event_type, payload, at FROM audit.ui_events WHERE case_id = %s",
            (scene.case_id,),
        ).fetchall()
        version = admin.execute(
            "SELECT timeline_version, last_inbound_at IS NOT NULL FROM chat.threads"
            " JOIN channel.connections USING (connection_id) WHERE case_id = %s",
            (scene.case_id,),
        ).fetchall()
    author = ("simulation", "participant", scene.thread_ref)
    assert turns == [
        (events[0], 1, *author, True, "message_received"),
        (events[1], 2, *author, True, "message_received"),
        (events[2], 3, *author, None, "message_received"),
    ]
    assert version == [(3, True)]
    assert job_types(scene) == ["conversation"] * 3
    assert case_rows(scene) == one_of_each(3)
    assert [outbox(scene, event) for event in events] == [("delivered", 1, None)] * 3
    for case_id, seq, event_type, payload, at in updates:
        body = {"schema_version": "1", "case_id": str(case_id), "seq": seq, "at": at.isoformat()}
        update = {**body, "event_type": event_type, "payload": payload}
        CONTRACTS["live_update"].model_validate_json(json.dumps(update))


ROUTING = [
    # kind, origin, direction, belongs to a conversation, jobs
    ("message_received", "participant", "inbound", True, ["conversation"]),
    ("message_received", "simulation", "inbound", True, ["conversation"]),
    ("web_reply_received", "participant", "inbound", True, ["conversation"]),
    ("message_edited", "participant", "inbound", True, ["conversation"]),
    ("message_edited", "simulation", "inbound", True, ["conversation"]),
    ("message_deleted", "participant", "inbound", True, []),
    ("message_deleted", "simulation", "inbound", True, []),
    ("outbound_intent", "bot", "outbound", True, []),
    ("outbound_intent", "investigator", "outbound", True, []),
    ("outbound_result", "bot", "none", True, []),
    ("outbound_result", "investigator", "none", True, []),
    ("delivery_status", "system", "none", True, []),
    ("page_snapshot", "system", "none", False, ["extraction"]),
    ("document_uploaded", "investigator", "none", False, ["document_extraction"]),
    ("document_uploaded", "system", "none", False, []),
]


def test_every_routing_row_is_tested(scene: Scene) -> None:
    with scene.case_db() as admin:
        rows = admin.execute("SELECT kind, origin FROM work.event_routing").fetchall()
    assert sorted(rows) == sorted((kind, origin) for kind, origin, *_ in ROUTING)


@pytest.mark.parametrize(("kind", "origin", "direction", "routed", "jobs"), ROUTING)
def test_each_event_starts_exactly_the_jobs_of_the_table(
    scene: Scene, kind: str, origin: str, direction: str, routed: bool, jobs: list[str]
) -> None:
    event = add_event(scene, "text", kind, origin, direction, routed=routed)
    relay_all(scene.server)
    assert outbox(scene, event) == ("delivered", 1, None)
    assert job_types(scene) == jobs
    turns = 0 if direction == "none" else 1
    assert (case_rows(scene)["inbox"], case_rows(scene)["turns"]) == (1, turns)


def test_a_page_without_text_starts_nothing(scene: Scene) -> None:
    add_event(scene, None, "page_snapshot", "system", "none", routed=False)
    relay_all(scene.server)
    assert (case_rows(scene)["inbox"], job_types(scene)) == (1, [])


NO_REPLY = {
    "paused": "UPDATE control.engagements SET mode = 'PAUSED' WHERE engagement_id = %(e)s",
    "manual": "UPDATE control.engagements SET mode = 'MANUAL' WHERE engagement_id = %(e)s",
    "expired": "UPDATE control.engagements SET expires_at = now() WHERE engagement_id = %(e)s",
    "held": "UPDATE chat.threads SET automation_hold = true WHERE engagement_id = %(e)s",
}


@pytest.mark.parametrize("reason", NO_REPLY)
def test_without_permission_to_reply_there_is_only_extraction(scene: Scene, reason: str) -> None:
    add_event(scene)
    relay_all(scene.server)
    with scene.case_db() as admin:
        admin.execute(NO_REPLY[reason].encode(), {"e": scene.engagement_id})
    event = add_event(scene)
    relay_all(scene.server)
    assert job_types(scene, event) == ["extraction"]


def edit(scene: Scene, message_ref: str, revision: int = 2) -> UUID:
    return add_event(scene, "new", "message_edited", message_ref=message_ref, revision=revision)


def test_an_edit_of_the_latest_message_is_answered(scene: Scene) -> None:
    add_event(scene, message_ref="m1")
    original = add_event(scene, message_ref="m2")
    relay_all(scene.server)
    first, second = edit(scene, "m2"), edit(scene, "m2", 3)
    relay_all(scene.server)
    assert job_types(scene, first) == job_types(scene, second) == ["conversation"]
    with scene.case_db() as admin:
        chain = admin.execute(
            "SELECT t.event_id, old.event_id FROM chat.turns t"
            " JOIN chat.turns old ON old.turn_id = t.supersedes_turn_id"
            " WHERE t.case_id = %s ORDER BY t.seq",
            (scene.case_id,),
        ).fetchall()
    assert chain == [(first, original), (second, first)]


@pytest.mark.parametrize("later", ["participant", "bot"])
def test_an_edit_of_an_older_message_is_only_extracted(scene: Scene, later: str) -> None:
    add_event(scene, message_ref="m1")
    if later == "bot":
        add_event(scene, "our reply", "outbound_intent", "bot", "outbound")
    else:
        add_event(scene, message_ref="m2")
    event = edit(scene, "m1")
    relay_all(scene.server)
    assert job_types(scene, event) == ["extraction"]


def test_an_original_that_arrives_after_its_edit_is_not_answered(scene: Scene) -> None:
    changed = edit(scene, "m1")
    original = add_event(scene, message_ref="m1")
    relay_all(scene.server)
    assert job_types(scene, changed) == ["conversation"]
    assert job_types(scene, original) == ["extraction"]


def add_proposals_and_finding(scene: Scene, event_id: UUID) -> None:
    """One proposal in each open state, a rejected one, and a finding from the event's text."""
    with scene.case_db() as admin, admin.transaction():
        for status in ("DRAFT", "NEEDS_REVIEW", "ALLOWED", "REJECTED"):
            admin.execute(
                "INSERT INTO chat.proposals (proposal_id, case_id, thread_id, engagement_id,"
                " action, reason_code, based_on_timeline_version, context_event_ids, epoch,"
                " status, expires_at) SELECT gen_random_uuid(), case_id, thread_id,"
                " engagement_id, 'wait', 'x', 1, '{}', 1, %s, now() + interval '1 hour'"
                " FROM chat.threads WHERE case_id = %s",
                (status, scene.case_id),
            )
        extraction, observation = uuid4(), uuid4()
        admin.execute(
            "INSERT INTO intel.extractions (extraction_id, case_id, event_id, event_revision,"
            " text_sha256, processor_version, state) SELECT %s, case_id, event_id, 1,"
            " text_sha256, 'test', 'COMPLETE' FROM work.inbox WHERE event_id = %s",
            (extraction, event_id),
        )
        admin.execute(
            "INSERT INTO intel.observations (observation_id, case_id, extraction_id, origin,"
            " obs_type, raw_value, claim_type, polarity, speaker_role)"
            " VALUES (%s, %s, %s, 'extracted', 'name', 'he', 'claimed', 'affirmed',"
            " 'participant')",
            (observation, scene.case_id, extraction),
        )
        admin.execute(
            "INSERT INTO intel.observation_sources (case_id, observation_id, event_id,"
            " text_sha256, start_cp, end_cp, excerpt) SELECT case_id, %s, event_id, text_sha256,"
            " 0, 2, 'he' FROM work.inbox WHERE event_id = %s",
            (observation, event_id),
        )


def test_a_deletion_stops_drafts_and_flags_findings(scene: Scene) -> None:
    original = add_event(scene, message_ref="m1")
    relay_all(scene.server)
    add_proposals_and_finding(scene, original)
    deletion = add_event(scene, None, "message_deleted", message_ref="m1", revision=2)
    relay_all(scene.server)
    with scene.case_db() as admin:
        states = admin.execute(
            "SELECT status FROM chat.proposals WHERE case_id = %s ORDER BY status",
            (scene.case_id,),
        ).fetchall()
        findings = admin.execute(
            "SELECT review_state, source_deleted_at IS NOT NULL FROM intel.observations"
            " WHERE case_id = %s",
            (scene.case_id,),
        ).fetchall()
        updates = admin.execute(
            "SELECT count(*) FROM audit.ui_events"
            " WHERE case_id = %s AND event_type = 'proposal.updated'",
            (scene.case_id,),
        ).fetchone()
    assert states == [("REJECTED",), ("STALE",), ("STALE",), ("STALE",)]
    assert findings == [("PENDING", True)]
    assert updates == (3,)
    assert job_types(scene, deletion) == []
    assert alerts(scene) == ["finding_source_deleted"]


def test_a_bad_event_does_not_stop_the_events_behind_it(scene: Scene) -> None:
    first = add_event(scene)
    unknown = add_event(scene, origin="system")  # The table has no such row.
    broken = add_event(scene)
    with scene.case_db() as admin:
        admin.execute(
            "CREATE FUNCTION public.refuse() RETURNS trigger LANGUAGE plpgsql AS"
            " $$ BEGIN RAISE EXCEPTION 'planted-text' USING ERRCODE = '22000'; END $$"
        )
        admin.execute(
            f"CREATE TRIGGER refuse BEFORE INSERT ON work.inbox FOR EACH ROW"
            f" WHEN (NEW.event_id = '{broken}') EXECUTE FUNCTION public.refuse()"
        )
        try:
            last = add_event(scene)
            relay_all(scene.server)
            assert outbox(scene, unknown) == ("pending", 1, "NOT_ROUTED")
            assert outbox(scene, broken) == ("pending", 1, "22000")
        finally:
            admin.execute("DROP FUNCTION public.refuse() CASCADE")
    assert [outbox(scene, event)[0] for event in (first, last)] == ["delivered"] * 2
    with scene.evidence_db() as admin:
        admin.execute("UPDATE transport.outbox SET next_run_at = now() WHERE state = 'pending'")
    relay_all(scene.server)
    assert outbox(scene, broken) == ("delivered", 2, None)
    assert outbox(scene, unknown) == ("pending", 2, "NOT_ROUTED")
    drop_pending(scene)


def drop_pending(scene: Scene) -> None:
    """Later tests share this server, so an event that can never succeed must not stay."""
    with scene.evidence_db() as admin:
        admin.execute("DELETE FROM transport.outbox WHERE state = 'pending'")


def test_two_relays_create_no_duplicates(scene: Scene) -> None:
    for _ in range(60):
        add_event(scene)
    barrier = Barrier(2)

    def run(_: int) -> None:
        barrier.wait(timeout=20)
        relay_all(scene.server)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(run, range(2)))
    assert case_rows(scene) == one_of_each(60)


def test_two_relays_with_the_same_event(scene: Scene) -> None:
    """The first one is slow and loses its lease while its transaction is open."""
    event = add_event(scene)
    with scene.case_db() as admin, scene.case_db() as observer, ThreadPoolExecutor(2) as pool:
        with admin.transaction():
            admin.execute("LOCK TABLE work.jobs")
            slow = pool.submit(relay_all, scene.server)
            wait_until(lambda: waiting(observer) == 1)
            with scene.evidence_db() as evidence:
                evidence.execute(
                    "UPDATE transport.outbox SET lease_until = now() - interval '1 second'"
                    " WHERE event_id = %s",
                    (event,),
                )
            second = pool.submit(relay_all, scene.server)
            wait_until(lambda: waiting(observer) == 2)
        slow.result(timeout=20)
        second.result(timeout=20)
    assert case_rows(scene) == one_of_each(1)
    assert outbox(scene, event) == ("delivered", 2, None)


def test_relays_take_turns_in_one_conversation(scene: Scene) -> None:
    """One relay writes an edit while the other handles the original, which is now outdated."""
    add_event(scene)
    relay_all(scene.server)
    changed = edit(scene, "m1")
    with scene.case_db() as admin, scene.case_db() as observer, ThreadPoolExecutor(2) as pool:
        with admin.transaction():
            # Reads work. The first relay stops after it looked for newer edits.
            admin.execute("LOCK TABLE chat.accounts IN SHARE MODE")
            one = pool.submit(relay_all, scene.server)
            wait_until(lambda: waiting(observer) == 1)
            original = add_event(scene, message_ref="m1")
            other = pool.submit(relay_all, scene.server)
            wait_until(lambda: waiting(observer) == 2)
        one.result(timeout=20)
        other.result(timeout=20)
    assert [outbox(scene, event) for event in (changed, original)] == [("delivered", 1, None)] * 2
    assert job_types(scene, changed) == ["conversation"]
    assert job_types(scene, original) == ["extraction"]


def waiting(observer: psycopg.Connection) -> int:
    row = observer.execute("SELECT count(DISTINCT pid) FROM pg_locks WHERE NOT granted").fetchone()
    assert row
    return int(row[0])


def expire_leases(scene: Scene) -> None:
    with scene.evidence_db() as admin:
        admin.execute(
            "UPDATE transport.outbox SET lease_until = now() - interval '1 second'"
            " WHERE lease_until IS NOT NULL"
        )


def test_it4_a_relay_killed_before_case_db_commits(scene: Scene) -> None:
    event = add_event(scene)
    settings = environment(scene.server)
    with scene.case_db() as admin, scene.case_db() as observer:
        with admin.transaction():
            admin.execute("LOCK TABLE work.jobs")
            with running(settings, "cybertrace.relay") as process:
                wait_until(lambda: waiting(observer) == 1)
                process.send_signal(signal.SIGKILL)
                process.wait(timeout=20)
        wait_until(lambda: waiting(observer) == 0)
    assert case_rows(scene) == dict.fromkeys(case_rows(scene), 0)
    assert outbox(scene, event)[0] == "pending"
    finish_with_a_new_process(scene, event)


def test_it4_a_relay_killed_after_case_db_commits(scene: Scene) -> None:
    """The dangerous side: case_db has the event, but the outbox does not know it."""
    event = add_event(scene)
    settings = environment(scene.server)
    with (
        scene.case_db() as admin,
        scene.case_db() as observer,
        scene.evidence_db() as evidence,
        scene.evidence_db() as evidence_observer,
        running(settings, "cybertrace.relay") as process,
        evidence.transaction(),
    ):
        with admin.transaction():
            admin.execute("LOCK TABLE work.jobs")
            wait_until(lambda: waiting(observer) == 1)
            evidence.execute("SELECT 1 FROM transport.outbox FOR UPDATE")
        wait_until(lambda: waiting(evidence_observer) == 1)
        assert case_rows(scene) == one_of_each(1)
        process.send_signal(signal.SIGKILL)
        process.wait(timeout=20)
    assert outbox(scene, event)[0] == "pending"
    finish_with_a_new_process(scene, event)


def finish_with_a_new_process(scene: Scene, event: UUID) -> None:
    expire_leases(scene)
    with running(environment(scene.server), "cybertrace.relay") as process:
        wait_until(lambda: outbox(scene, event)[0] == "delivered")
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=20) == 0
    assert case_rows(scene) == one_of_each(1)


def in_relay(scene: Scene, work: Callable[[Relay], Awaitable[object]]) -> None:
    async def run(engines: Mapping[Database, AsyncEngine]) -> None:
        await work(Relay(engines))

    with_engines(scene.server, "relay", run)


def make_old(scene: Scene, *events: UUID) -> None:
    """Evidence cannot be changed, not even by its owner, so the triggers are off for this."""
    with scene.evidence_db() as admin, admin.transaction():
        admin.execute("SET LOCAL session_replication_role = replica")
        admin.execute(
            "UPDATE capture.events SET captured_at = now() - interval '6 minutes'"
            " WHERE event_id = ANY (%s)",
            (list(events),),
        )


def test_the_sweep_finds_what_case_db_never_got(scene: Scene) -> None:
    lost, unqueued = add_event(scene), add_event(scene)
    with scene.evidence_db() as admin:
        admin.execute(
            "UPDATE transport.outbox SET state = 'delivered', delivered_at = now()"
            " WHERE event_id = %s",
            (lost,),
        )
        admin.execute("DELETE FROM transport.outbox WHERE event_id = %s", (unqueued,))
    latest = add_event(scene)  # The highest number arrives. That proves nothing about the others.
    relay_all(scene.server)
    in_relay(scene, lambda relay: relay.sweep())
    assert outbox(scene, lost)[0] == "delivered"  # Too young: it could still be on its way.
    make_old(scene, lost, unqueued)
    in_relay(scene, lambda relay: relay.sweep())
    assert [outbox(scene, event)[0] for event in (lost, unqueued)] == ["pending"] * 2
    relay_all(scene.server)
    in_relay(scene, lambda relay: relay.sweep())
    assert [outbox(scene, x)[0] for x in (lost, unqueued, latest)] == ["delivered"] * 3
    assert case_rows(scene) == one_of_each(3)


def test_late_events_raise_one_alert_per_case(scene: Scene) -> None:
    events = [add_event(scene, origin="system") for _ in range(3)]
    in_relay(scene, lambda relay: relay.alert_late_events())
    assert alerts(scene) == []
    make_old(scene, *events)
    for _ in range(2):
        in_relay(scene, lambda relay: relay.alert_late_events())
    assert alerts(scene) == ["relay_delayed"]
    drop_pending(scene)


def test_the_relay_cannot_read_text(scene: Scene) -> None:
    add_event(scene, "planted")
    login = next(x for x in LOGINS if x.name == "evidence_relay")
    with (
        connect_login(scene.server, login) as relay,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        relay.execute("SELECT canonical_text FROM capture.events")
    relay_all(scene.server)
