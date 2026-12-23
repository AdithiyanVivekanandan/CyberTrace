"""Step 18: one value in two conversations becomes one reviewable link, never an identity."""

from dataclasses import replace
from uuid import uuid4

import pytest
from cybertrace_contracts.agents import Relation

from cybertrace.domains.intelligence.correlate import MAX_ACCOUNTS, exact_and_similar, from_agent
from cybertrace.domains.intelligence.correlate_repo import Finding
from tests.conftest import PostgresServer
from tests.integration.dispatch.harness import change
from tests.integration.scene import Scene
from tests.integration.worker.harness import (
    approved_scene,
    drain,
    jobs,
    real_steps,
    rows,
    say,
)


def second_chat(scene: Scene, provider: str = "simulated") -> Scene:
    """Another conversation of the same case, on another connection."""
    other = replace(
        scene, connection_id=uuid4(), engagement_id=uuid4(), route_id=uuid4(), thread_ref="2002"
    )
    with scene.case_db() as admin, admin.transaction():
        admin.execute(
            "INSERT INTO channel.connections (connection_id, tenant_id, provider, label,"
            " account_ref, secret_ref, environment, receive_mode, auth_state)"
            " VALUES (%s, %s, %s, 'Second', %s, 'test_bot', 'simulated', 'fixture', 'SIMULATED')",
            (other.connection_id, scene.tenant_id, provider, str(other.connection_id)),
        )
        admin.execute(
            "INSERT INTO control.engagements (engagement_id, tenant_id, case_id, participant_id,"
            " connection_id, objective, expires_at, created_by)"
            " VALUES (%s, %s, %s, %s, %s, 'test', now() + interval '1 day', %s)",
            (
                other.engagement_id,
                scene.tenant_id,
                scene.case_id,
                scene.participant_id,
                other.connection_id,
                scene.user_id,
            ),
        )
        admin.execute(
            "INSERT INTO control.thread_routes (route_id, case_id, engagement_id, connection_id,"
            " provider_thread_ref, created_by) VALUES (%s, %s, %s, %s, '2002', %s)",
            (
                other.route_id,
                scene.case_id,
                other.engagement_id,
                other.connection_id,
                scene.user_id,
            ),
        )
    return other


def links(scene: Scene) -> list[tuple]:  # type: ignore[type-arg]
    return rows(
        scene,
        "SELECT l.relation_type, v.strength, v.status, v.revision FROM intel.links l"
        " JOIN intel.link_versions v USING (link_id) WHERE l.case_id = %s"
        " ORDER BY l.relation_type, v.revision",
    )


def chats(server: PostgresServer, first: str, second: str) -> Scene:
    scene = approved_scene(server)
    change(scene, "UPDATE control.engagements SET reply_allowed = false WHERE case_id = %s")
    other = second_chat(scene)
    say(server, scene, first)
    say(server, other, second)
    drain(server, real_steps())
    return scene


def test_the_same_upi_id_in_two_chats_is_one_exact_link(
    migrated_server: PostgresServer,
) -> None:
    scene = chats(migrated_server, "pay me at ravi.kumar@okaxis", "my id is ravi.kumar@okaxis")
    assert links(scene) == [("shared_payment_identifier", "exact", "PENDING", 1)]
    assert {job[0] for job in jobs(scene)} == {"COMPLETE"}


def test_a_near_miss_is_only_a_weak_hint(migrated_server: PostgresServer) -> None:
    scene = chats(migrated_server, "pay me at ravi.kumar@okaxis", "my id is ravi.kumar1@okaxis")
    assert links(scene) == [("similar_identifier", "weak", "PENDING", 1)]


def test_a_value_that_is_only_mentioned_is_not_linked(migrated_server: PostgresServer) -> None:
    scene = chats(migrated_server, "I never use ravi.kumar@okaxis", "hello")
    assert links(scene) == []


def test_a_rejected_finding_retires_its_link_and_a_repeat_changes_nothing(
    migrated_server: PostgresServer,
) -> None:
    scene = chats(migrated_server, "pay me at ravi.kumar@okaxis", "my id is ravi.kumar@okaxis")
    again = (
        "UPDATE work.jobs SET status = 'QUEUED', attempts = 0, next_run_at = now()"
        " WHERE case_id = %s AND job_type = 'correlation'"
    )
    change(scene, again)
    drain(migrated_server, real_steps())
    assert links(scene) == [("shared_payment_identifier", "exact", "PENDING", 1)]
    change(
        scene,
        "UPDATE intel.observations SET review_state = 'REJECTED' WHERE observation_id ="
        " (SELECT observation_id FROM intel.observations WHERE case_id = %s LIMIT 1)",
    )
    change(scene, again)
    drain(migrated_server, real_steps())
    assert links(scene) == [("shared_payment_identifier", "exact", "SUPERSEDED", 1)]


def test_a_very_common_value_makes_no_links_and_is_counted() -> None:
    found = [Finding(uuid4(), uuid4(), "phone", "+919876543210") for _ in range(MAX_ACCOUNTS + 1)]
    assert exact_and_similar(found, []) == ([], 1)


@pytest.mark.parametrize(
    ("kind", "strength", "kept"),
    [
        ("similar_narrative", "weak", 1),
        ("shared_contact_claim", "exact", 0),  # Its findings were not affirmed by the accounts.
    ],
)
def test_the_agents_relations_pass_the_same_rules(kind: str, strength: str, kept: int) -> None:
    one, other, cited = uuid4(), uuid4(), uuid4()
    relation = Relation.model_validate(
        {
            "account_a": one,
            "account_b": other,
            "relation_type": kind,
            "strength": strength,
            "observation_ids": [cited],
            "explanation": "Alike.",
        }
    )
    assert len(from_agent([relation], eligible=set(), standing={cited})) == kept
