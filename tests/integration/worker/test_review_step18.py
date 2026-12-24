"""Two extraction jobs starting together must produce a single reviewed-link candidate."""

import asyncio
from dataclasses import replace

from cybertrace_contracts.agents import ExtractionRequest, MentionsResult

from cybertrace.agents import rules
from cybertrace.agents.port import AgentModel
from cybertrace.agents.team import build_team
from tests.conftest import PostgresServer
from tests.integration.dispatch.harness import change
from tests.integration.worker.harness import (
    Make,
    approved_scene,
    drain,
    jobs,
    real_steps,
    say,
    with_workers,
)
from tests.integration.worker.test_correlation import links, second_chat


def test_two_concurrent_extractions_make_one_exact_link(
    migrated_server: PostgresServer,
) -> None:
    scene = approved_scene(migrated_server)
    change(scene, "UPDATE control.engagements SET reply_allowed = false WHERE case_id = %s")
    other = second_chat(scene)
    say(migrated_server, scene, "pay me at review.match@okaxis")
    say(migrated_server, other, "my id is review.match@okaxis")

    ready = asyncio.Barrier(2)

    async def extract(request: ExtractionRequest, model: AgentModel) -> MentionsResult:
        await asyncio.wait_for(ready.wait(), timeout=10)
        return rules.extract(request, model)

    team = build_team()
    team = replace(team, extraction=replace(team.extraction, function=extract))

    async def two_extractions(make: Make) -> None:
        ran = await asyncio.gather(make().run_once(), make().run_once())
        assert list(ran) == [True, True]

    with_workers(migrated_server, real_steps(team=team), two_extractions)
    drain(migrated_server, real_steps())
    assert links(scene) == [("shared_payment_identifier", "exact", "PENDING", 1)]
    assert all(status == "COMPLETE" for status, _, _ in jobs(scene))
