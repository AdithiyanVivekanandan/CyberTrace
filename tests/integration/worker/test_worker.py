"""Jobs survive failures, slow agents and lost leases with one result each."""

import asyncio
import json
import signal
from collections.abc import Mapping, Sequence
from uuid import UUID

import psycopg
import pytest
from cybertrace_contracts.registry import CONTRACTS

from cybertrace.db.logins import Database
from cybertrace.gateway.client import Checked
from cybertrace.worker.graph import Step
from tests.conftest import PostgresServer
from tests.integration.evidence import add_event, relay_all
from tests.integration.scene import Scene, add_scene
from tests.integration.worker.harness import (
    Make,
    Steps,
    drain,
    expire_leases,
    jobs,
    journal,
    rows,
    run_now,
    runs,
    with_workers,
)
from tests.integration.worker.steps import GATE, Answer, Call, answer, example_steps
from tests.processes import environment, running, wait_until

MARKER = "planted-marker-98765"
# For each checkpoint table: every row of the case, and the rows that hold the marker.
CHECKPOINT_QUERIES = [
    (
        "SELECT count(*) FROM workflow.checkpoints WHERE thread_id IN"
        " (SELECT job_id::text FROM work.jobs WHERE case_id = %s)",
        "SELECT count(*) FROM workflow.checkpoints WHERE thread_id IN"
        " (SELECT job_id::text FROM work.jobs WHERE case_id = %s)"
        " AND position(%s in checkpoint::text || metadata::text) > 0",
    ),
    (
        "SELECT count(*) FROM workflow.checkpoint_blobs WHERE thread_id IN"
        " (SELECT job_id::text FROM work.jobs WHERE case_id = %s)",
        "SELECT count(*) FROM workflow.checkpoint_blobs WHERE thread_id IN"
        " (SELECT job_id::text FROM work.jobs WHERE case_id = %s)"
        " AND position(convert_to(%s, 'UTF8') in blob) > 0",
    ),
    (
        "SELECT count(*) FROM workflow.checkpoint_writes WHERE thread_id IN"
        " (SELECT job_id::text FROM work.jobs WHERE case_id = %s)",
        "SELECT count(*) FROM workflow.checkpoint_writes WHERE thread_id IN"
        " (SELECT job_id::text FROM work.jobs WHERE case_id = %s)"
        " AND position(convert_to(%s, 'UTF8') in blob) > 0",
    ),
]


def add_job(server: PostgresServer, mode: str = "PAUSED", text: str = MARKER) -> tuple[Scene, UUID]:
    """A paused engagement gives an extraction job, a running one a conversation job."""
    scene = add_scene(server, mode=mode)
    event = add_event(scene, text)
    relay_all(server)
    return scene, event


def with_call(call: Call) -> Steps:
    def steps(engines: Mapping) -> dict[str, Sequence[Step]]:  # type: ignore[type-arg]
        return example_steps(engines, call)

    return steps


def live_updates_are_valid(scene: Scene) -> list[str]:
    found = rows(
        scene,
        "SELECT seq, event_type, payload, at FROM audit.ui_events WHERE case_id = %s ORDER BY seq",
    )
    states = []
    for seq, event_type, payload, at in found:
        update = {"schema_version": "1", "case_id": str(scene.case_id), "seq": seq}
        update |= {"at": at.isoformat(), "event_type": event_type, "payload": payload}
        CONTRACTS["live_update"].model_validate_json(json.dumps(update))
        if event_type == "job.updated":
            states.append(payload["status"])
    return states


def test_a_job_commits_its_result_once(migrated_server: PostgresServer) -> None:
    scene, _ = add_job(migrated_server)
    drain(migrated_server, example_steps)
    drain(migrated_server, example_steps)
    assert jobs(scene) == [("COMPLETE", 1, None)]
    assert runs(scene) == [("extraction", 1, 1, "ok", None)]
    assert journal(scene, "test.result") == 1
    assert live_updates_are_valid(scene) == ["QUEUED", "COMPLETE"]


async def raising(text: str) -> Checked[Answer]:
    raise RuntimeError(text)


async def hanging(text: str) -> Checked[Answer]:
    await asyncio.Event().wait()
    raise AssertionError("unreachable")


async def invalid(text: str) -> Checked[Answer]:
    raise ValueError(text)


@pytest.mark.parametrize(
    ("call", "outcome", "code"),
    [
        (raising, "error", "RuntimeError"),
        (hanging, "timeout", "TIMEOUT"),
        (invalid, "invalid_output", "INVALID_OUTPUT"),
    ],
)
def test_a_failed_call_is_recorded_and_nothing_else(
    migrated_server: PostgresServer, call: Call, outcome: str, code: str
) -> None:
    scene, _ = add_job(migrated_server)

    async def work(make: Make) -> None:
        await make(agent_timeout_s=0.3).run_once()

    with_workers(migrated_server, with_call(call), work)
    assert jobs(scene) == [("RETRY_WAIT", 1, code)]
    assert runs(scene) == [("extraction", 1, 1, outcome, code)]
    assert journal(scene, "test.result") == 0


def test_the_last_attempt_waits_and_is_then_dead_lettered(
    migrated_server: PostgresServer,
) -> None:
    scene, _ = add_job(migrated_server)
    with scene.case_db() as admin:
        admin.execute("UPDATE work.jobs SET max_attempts = 1 WHERE case_id = %s", (scene.case_id,))
    drain(migrated_server, with_call(raising))
    assert jobs(scene) == [("RETRY_WAIT", 1, "RuntimeError")]
    run_now(scene)
    drain(migrated_server, with_call(raising))
    assert jobs(scene) == [("DEAD_LETTER", 1, "MAX_ATTEMPTS")]
    assert live_updates_are_valid(scene) == ["QUEUED", "RETRY_WAIT", "DEAD_LETTER"]


def test_a_retry_continues_after_the_last_finished_step(migrated_server: PostgresServer) -> None:
    scene, _ = add_job(migrated_server, mode="ACTIVE")
    drain(migrated_server, with_call(raising))
    run_now(scene)
    drain(migrated_server, example_steps)
    assert journal(scene, "test.first") == 1
    assert journal(scene, "test.result") == 1
    assert [(attempt, number, outcome) for _, attempt, number, outcome, _ in runs(scene)] == [
        (1, 1, "error"),
        (2, 1, "ok"),
    ]


def test_checkpoints_hold_no_message_text(migrated_server: PostgresServer) -> None:
    scene, _ = add_job(migrated_server, mode="ACTIVE")
    drain(migrated_server, with_call(raising))  # The error quotes the message.
    run_now(scene)
    drain(migrated_server, example_steps)
    for total, found in CHECKPOINT_QUERIES:
        assert rows(scene, total)[0][0] > 0, total
        assert rows(scene, found, scene.case_id, MARKER) == [(0,)], found


def test_a_lost_lease_cancels_a_running_call(migrated_server: PostgresServer) -> None:
    scene, _ = add_job(migrated_server)
    called, cancelled = asyncio.Event(), asyncio.Event()

    async def call(text: str) -> Checked[Answer]:
        called.set()
        try:
            return await hanging(text)
        finally:
            cancelled.set()

    async def work(make: Make) -> None:
        running_job = asyncio.create_task(make(lease_s=2).run_once())
        await called.wait()
        expire_leases(scene)
        async with asyncio.timeout(10):
            await running_job
        assert cancelled.is_set()

    with_workers(migrated_server, with_call(call), work)
    assert jobs(scene) == [("RUNNING", 1, None)]  # Left for the worker that reclaims it.
    assert journal(scene, "test.result") == 0


def test_a_worker_that_wakes_after_losing_its_lease_writes_nothing(
    migrated_server: PostgresServer,
) -> None:
    scene, _ = add_job(migrated_server)
    called, wake = asyncio.Event(), asyncio.Event()

    async def call(text: str) -> Checked[Answer]:
        if not called.is_set():
            called.set()
            await wake.wait()
        return await answer(text)

    async def work(make: Make) -> None:
        stale = asyncio.create_task(make().run_once())
        await called.wait()
        expire_leases(scene)
        await make().run_once()
        wake.set()
        await stale

    with_workers(migrated_server, with_call(call), work)
    assert jobs(scene) == [("COMPLETE", 2, None)]
    assert journal(scene, "test.result") == 1
    assert [(attempt, outcome) for _, attempt, _, outcome, _ in runs(scene)] == [
        (1, None),
        (2, "ok"),
    ]


def test_a_worker_that_is_stopped_gives_its_job_back(migrated_server: PostgresServer) -> None:
    scene, _ = add_job(migrated_server)
    called = asyncio.Event()

    async def call(text: str) -> Checked[Answer]:
        called.set()
        return await hanging(text)

    async def work(make: Make) -> None:
        job = asyncio.create_task(make().run_once())
        await called.wait()
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job

    with_workers(migrated_server, with_call(call), work)
    assert jobs(scene) == [("RETRY_WAIT", 1, "WORKER_STOPPED")]


def worker_settings(server: PostgresServer) -> dict[str, str]:
    return environment(server)


def hold(database: psycopg.Connection, stage: str, scene: Scene) -> None:
    """Stop a worker at one stage by holding the lock that the stage needs."""
    if stage == "reading":
        database.execute("LOCK TABLE capture.custody IN EXCLUSIVE MODE")
    elif stage == "calling":
        database.execute("SELECT pg_advisory_xact_lock(%s)", (GATE,))
    else:
        database.execute(
            "SELECT 1 FROM control.cases WHERE case_id = %s FOR UPDATE", (scene.case_id,)
        )


def waiting_for_a_lock(server: PostgresServer) -> bool:
    with server.connect_as_superuser() as admin:
        found = admin.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
            " AND usename IN ('case_worker', 'evidence_worker')"
        ).fetchone()
    return bool(found and found[0])


@pytest.mark.parametrize("stage", ["reading", "calling", "committing"])
def test_it9_a_killed_worker_leaves_one_result(migrated_server: PostgresServer, stage: str) -> None:
    scene, _ = add_job(migrated_server)
    database = Database.EVIDENCE if stage == "reading" else Database.CASE
    settings = worker_settings(migrated_server)
    with migrated_server.connect_as_superuser(database) as holder, holder.transaction():
        hold(holder, stage, scene)
        with running(settings, "tests.integration.worker.steps") as first:
            wait_until(lambda: waiting_for_a_lock(migrated_server))
            first.send_signal(signal.SIGKILL)
            first.wait()
    with running(settings, "tests.integration.worker.steps"):
        wait_until(lambda: jobs(scene)[0][0] == "COMPLETE", 30)
    assert jobs(scene) == [("COMPLETE", 2, None)]
    assert journal(scene, "test.result") == 1
    outcomes = [(attempt, outcome) for _, attempt, _, outcome, _ in runs(scene)]
    # Killed while reading, the first attempt had not called an agent yet.
    assert outcomes == ([(2, "ok")] if stage == "reading" else [(1, None), (2, "ok")])


def test_fifty_jobs_across_four_workers_finish_once_each(
    migrated_server: PostgresServer,
) -> None:
    scene = add_scene(migrated_server, mode="PAUSED")
    for number in range(50):
        add_event(scene, f"message {number}")
    relay_all(migrated_server)
    settings = worker_settings(migrated_server)
    module = "tests.integration.worker.steps"
    with (
        running(settings, module),
        running(settings, module),
        running(settings, module),
        running(settings, module),
    ):
        wait_until(lambda: [job[0] for job in jobs(scene)] == ["COMPLETE"] * 50, 60)
    assert jobs(scene) == [("COMPLETE", 1, None)] * 50
    assert journal(scene, "test.result") == 50
