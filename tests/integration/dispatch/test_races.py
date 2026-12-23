"""Real dispatcher processes against pauses and against each other."""

import hashlib
import random
import time
from uuid import UUID, uuid4

import psycopg

from cybertrace.db.logins import LOGINS, Database
from tests.conftest import PostgresServer, connect_login
from tests.integration.scene import Scene, add_scene
from tests.integration.worker.harness import rows
from tests.processes import environment, running, wait_until

API = next(x for x in LOGINS if x.process == "api" and x.database == Database.CASE)
TEXT = "On my way."
RACES = 500
ATTEMPTS = (
    "SELECT count(*) FROM chat.dispatch_attempts a JOIN chat.dispatches d USING (dispatch_id)"
    " WHERE d.engagement_id = %s"
)
NEXT_IN_LINE = (
    "SELECT engagement_id FROM chat.dispatches WHERE case_id = %s AND status = 'QUEUED'"
    " AND NOT engagement_id = ANY(%s) ORDER BY updated_at, dispatch_id OFFSET %s LIMIT 1"
)


def add_waiting_sends(scene: Scene, engagements: int, sends_each: int) -> list[UUID]:
    """Active engagements of one case, each with a thread and queued messages by hand."""
    found = []
    digest = hashlib.sha256(TEXT.encode()).digest()
    with scene.case_db() as admin:
        for number in range(engagements):
            engagement, route, thread = uuid4(), uuid4(), uuid4()
            ref = f"race-{number}"
            admin.execute(
                "INSERT INTO control.engagements (engagement_id, tenant_id, case_id,"
                " participant_id, connection_id, objective, reply_allowed, expires_at,"
                " created_by) VALUES (%s, %s, %s, %s, %s, 'test', true,"
                " now() + interval '1 day', %s)",
                (engagement, scene.tenant_id, scene.case_id, scene.participant_id,
                 scene.connection_id, scene.user_id),
            )  # fmt: skip
            admin.execute(
                "UPDATE control.engagements SET mode = 'ACTIVE', approved_by = %s"
                " WHERE engagement_id = %s",
                (scene.user_id, engagement),
            )
            admin.execute(
                "INSERT INTO control.thread_routes (route_id, case_id, engagement_id,"
                " connection_id, provider_thread_ref, created_by)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                (route, scene.case_id, engagement, scene.connection_id, ref, scene.user_id),
            )
            admin.execute(
                "INSERT INTO chat.threads (thread_id, case_id, engagement_id, route_id,"
                " connection_id, provider_thread_ref) VALUES (%s, %s, %s, %s, %s, %s)",
                (thread, scene.case_id, engagement, route, scene.connection_id, ref),
            )
            for _ in range(sends_each):
                admin.execute(
                    "INSERT INTO chat.dispatches (dispatch_id, action_id, case_id, thread_id,"
                    " engagement_id, kind, origin, actor_user_id, content_text, content_sha256,"
                    " epoch) VALUES (%s, %s, %s, %s, %s, 'chat_message', 'investigator', %s,"
                    " %s, %s, 1)",
                    (uuid4(), uuid4(), scene.case_id, thread, engagement, scene.user_id,
                     TEXT, digest),
                )  # fmt: skip
            found.append(engagement)
    return found


def statuses(scene: Scene) -> dict[str, int]:
    query = "SELECT status, count(*) FROM chat.dispatches WHERE case_id = %s GROUP BY status"
    return dict(rows(scene, query))


def attempts(connection: psycopg.Connection, engagement: UUID) -> int:
    """Sends of the engagement that ever reached SUBMITTING."""
    row = connection.execute(ATTEMPTS, (engagement,)).fetchone()
    assert row
    return int(row[0])


def pause(api: psycopg.Connection, scene: Scene, engagement: UUID) -> int:
    """Pause as the API does. Returns the sends that existed when the pause committed."""
    with api.transaction():
        api.execute(
            "SELECT set_config('app.user_id', %s, true), set_config('app.case_id', %s, true)",
            (str(scene.user_id), str(scene.case_id)),
        )
        api.execute(
            "SELECT * FROM control.engagement_command(%s, 'pause', 1, %s, %s)",
            (engagement, f"pause:{engagement}", hashlib.sha256(b"pause").digest()),
        )
        return attempts(api, engagement)  # The pause still holds the engagement lock.


def settings(server: PostgresServer) -> dict[str, str]:
    return environment(server, CYBERTRACE_LOG_LEVEL="WARNING")


def test_it1_no_send_starts_after_a_pause_commits(migrated_server: PostgresServer) -> None:
    scene = add_scene(migrated_server)
    add_waiting_sends(scene, 3 * RACES, 1)
    near = random.Random(1)  # noqa: S311 - not a secret
    at_pause: dict[UUID, int] = {}
    env = settings(migrated_server)
    with (
        running(env, "cybertrace.dispatcher"),
        running(env, "cybertrace.dispatcher"),
        connect_login(migrated_server, API) as api,
        scene.case_db() as admin,
    ):
        wait_until(lambda: statuses(scene).get("ACCEPTED", 0) > 0)
        for _ in range(RACES):
            values = (scene.case_id, list(at_pause), near.randrange(3))
            row = admin.execute(NEXT_IN_LINE, values).fetchone()
            assert row, "the dispatchers ran out of work before the races were done"
            # Spreads the pauses over every step of a send. Nothing is synchronised by it.
            time.sleep(near.uniform(0, 0.02))
            at_pause[row[0]] = pause(api, scene, row[0])
        admin.execute(  # The races are done. The rest of the queue need not be sent.
            "UPDATE chat.dispatches SET status = 'CANCELED' WHERE case_id = %s"
            " AND status = 'QUEUED' AND NOT engagement_id = ANY(%s)",
            (scene.case_id, list(at_pause)),
        )
        wait_until(lambda: not {"QUEUED", "SUBMITTING"} & statuses(scene).keys(), 120)
        late = [e for e, count in at_pause.items() if attempts(admin, e) != count]
    assert late == []
    assert 0 < sum(at_pause.values()) < RACES  # Each side won some of the races.
    assert statuses(scene).keys() == {"ACCEPTED", "CANCELED"}
    modes = "SELECT DISTINCT mode FROM control.engagements WHERE engagement_id = ANY(%s)"
    assert rows(scene, modes, list(at_pause)) == [("PAUSED",)]


def test_two_dispatchers_cannot_pass_the_hourly_limit(migrated_server: PostgresServer) -> None:
    scene = add_scene(migrated_server)
    [engagement] = add_waiting_sends(scene, 1, 12)
    with scene.case_db() as admin:
        admin.execute(
            "UPDATE control.engagements SET max_sends_per_hour = 3 WHERE engagement_id = %s",
            (engagement,),
        )
    env = settings(migrated_server)
    waiting = (
        "SELECT count(*) FROM chat.dispatches WHERE case_id = %s AND reconcile_note ="
        " 'RATE_LIMITED'"
    )
    with running(env, "cybertrace.dispatcher"), running(env, "cybertrace.dispatcher"):
        wait_until(lambda: rows(scene, waiting)[0][0] == 9, 60)
    assert statuses(scene) == {"ACCEPTED": 3, "QUEUED": 9}
