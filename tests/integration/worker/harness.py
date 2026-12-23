"""Runs workers in the test process, and looks at what they left behind."""

import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import timedelta

from cybertrace.agents.team import Team, build_team
from cybertrace.db.logins import Database
from cybertrace.domains.conversations import judge
from cybertrace.evidence.reader import EvidenceReader
from cybertrace.gateway.client import Completer
from cybertrace.gateway.schemas import ModelAnswer, ModelCall
from cybertrace.worker.checkpoints import open_checkpointer
from cybertrace.worker.graph import Step
from cybertrace.worker.runner import Worker
from cybertrace.worker.steps import build_steps
from cybertrace.worker.tools import Tools
from tests.conftest import PostgresServer
from tests.integration.evidence import add_event, relay_all, with_engines
from tests.integration.scene import Scene, add_scene

Make = Callable[..., Worker]
Steps = Callable[[Mapping], dict[str, Sequence[Step]]]  # type: ignore[type-arg]


def with_workers[Result](
    server: PostgresServer, steps: Steps, work: Callable[[Make], Awaitable[Result]]
) -> Result:
    """Run async code that can make any number of workers over one set of pools."""

    async def run(engines: Mapping) -> Result:  # type: ignore[type-arg]
        async with open_checkpointer(server.settings()) as checkpointer:

            def make(lease_s: float = 30, agent_timeout_s: float = 20) -> Worker:
                return Worker(
                    engines[Database.CASE],
                    steps(engines),
                    checkpointer,
                    timedelta(seconds=lease_s),
                    agent_timeout_s,
                )

            return await work(make)

    return with_engines(server, "worker", run)


def drain(server: PostgresServer, steps: Steps) -> None:
    """Run every job that is ready."""

    async def work(make: Make) -> None:
        worker = make()
        while await worker.run_once():
            pass

    with_workers(server, steps, work)


ALLOW = '{"category": "none", "verdict": "allow"}'


class ScriptedModel:
    """Answers each call with the next reply, then repeats the last one. Keeps what it was sent.

    The second check of a draft is answered apart from the script, with `judgement`.
    """

    def __init__(self, *replies: str, judgement: str = ALLOW) -> None:
        self.replies = list(replies) or [reply("wait")]
        self.calls: list[ModelCall] = []
        self.judgement = judgement
        self.judged: list[ModelCall] = []

    async def complete(self, call: ModelCall) -> ModelAnswer:
        if call.messages[0].content == judge.SYSTEM:
            self.judged.append(call)
            text = self.judgement
        else:
            self.calls.append(call)
            text = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return ModelAnswer(text=text, complete=True, model_name="scripted", location="local")


def reply(action: str, draft: str | None = None, turns: Sequence[int] = (1,)) -> str:
    answer = {"action": action, "reason_code": "TEST", "draft": draft, "turns": list(turns)}
    return json.dumps(answer, ensure_ascii=False)


def real_steps(model: Completer | None = None, team: Team | None = None) -> Steps:
    """The steps a worker really runs, with a scripted model."""

    def steps(engines: Mapping) -> dict[str, Sequence[Step]]:  # type: ignore[type-arg]
        tools = Tools(EvidenceReader(engines), team or build_team(), model or ScriptedModel())
        return build_steps(tools)

    return steps


def approved_scene(server: PostgresServer) -> Scene:
    """An engagement in which the agent may reply and ask by itself."""
    scene = add_scene(server)
    with scene.case_db() as admin:
        admin.execute(
            "UPDATE control.engagements SET allowed_actions = '{auto_reply,ask_questions}'"
            " WHERE case_id = %s",
            (scene.case_id,),
        )
    return scene


def say(server: PostgresServer, scene: Scene, *messages: str) -> None:
    for message in messages:
        add_event(scene, message)
    relay_all(server)


def rows(scene: Scene, query: str, *values: object) -> list[tuple]:  # type: ignore[type-arg]
    with scene.case_db() as admin:
        return admin.execute(query.encode(), values or (scene.case_id,)).fetchall()


def jobs(scene: Scene) -> list[tuple]:  # type: ignore[type-arg]
    return rows(
        scene,
        "SELECT status, attempts, last_error_code FROM work.jobs WHERE case_id = %s"
        " ORDER BY created_at",
    )


def runs(scene: Scene) -> list[tuple]:  # type: ignore[type-arg]
    return rows(
        scene,
        "SELECT agent, attempt, invocation_no, outcome, error_code FROM work.agent_runs"
        " WHERE case_id = %s ORDER BY started_at, invocation_no",
    )


def journal(scene: Scene, action: str) -> int:
    query = "SELECT count(*) FROM audit.journal WHERE case_id = %s AND action = %s"
    return int(rows(scene, query, scene.case_id, action)[0][0])


def expire_leases(scene: Scene) -> None:
    with scene.case_db() as admin:
        admin.execute(
            "UPDATE work.jobs SET lease_until = now() - interval '1 second' WHERE case_id = %s",
            (scene.case_id,),
        )


def run_now(scene: Scene) -> None:
    with scene.case_db() as admin:
        admin.execute(
            "UPDATE work.jobs SET next_run_at = now() WHERE case_id = %s", (scene.case_id,)
        )


def forget_jobs(server: PostgresServer) -> None:
    with server.connect_as_superuser(Database.CASE) as admin:
        admin.execute(
            "UPDATE work.jobs SET status = 'COMPLETE', lease_token = NULL, lease_until = NULL"
            " WHERE status <> 'COMPLETE'"
        )
