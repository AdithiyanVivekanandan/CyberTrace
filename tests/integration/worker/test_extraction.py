"""Step 11: a message goes in, and findings come out that point at its exact characters."""

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from cybertrace_contracts.agents import ExtractionRequest, MentionsResult

from cybertrace.agents.team import TEAM, Agent, TeamAgents
from cybertrace.capture.app import create_app
from cybertrace.core.config import CaptureSettings
from cybertrace.evidence.reader import EvidenceReader
from cybertrace.worker.graph import Step
from cybertrace.worker.steps import Tools, build_steps
from tests.conftest import PostgresServer
from tests.integration.capture.conftest import WEBHOOK_SECRET, element, post_batch
from tests.integration.evidence import add_event, relay_all
from tests.integration.scene import Scene, add_scene
from tests.integration.worker.harness import drain, jobs, rows, runs
from tests.serving import serve

TEXT = "Sir 😀 indha number ku call pannunga 98765 43210, illa na ravi@okaxis 🙏"


def real_steps(team: TeamAgents = TEAM) -> Callable[[Mapping[Any, Any]], dict[str, Sequence[Step]]]:
    def steps(engines: Mapping[Any, Any]) -> dict[str, Sequence[Step]]:
        return build_steps(Tools(EvidenceReader(engines), team))

    return steps


def findings(scene: Scene) -> list[tuple]:  # type: ignore[type-arg]
    return rows(
        scene,
        "SELECT o.obs_type, o.raw_value, o.normalized_value, s.start_cp, s.end_cp,"
        " s.text_sha256, o.polarity, o.source_deleted_at IS NOT NULL, s.page"
        " FROM intel.observations o JOIN intel.observation_sources s USING (observation_id)"
        " WHERE o.case_id = %s ORDER BY s.start_cp",
    )


@pytest.mark.parametrize("mode", ["PAUSED", "ACTIVE"])
def test_message_in_observation_out(
    migrated_server: PostgresServer, tmp_path: Path, mode: str
) -> None:
    scene = add_scene(migrated_server, mode=mode)
    (tmp_path / "test_bot_webhook").write_text(WEBHOOK_SECRET)
    settings = CaptureSettings(secrets_dir=tmp_path)
    with serve(create_app(settings, migrated_server.settings())) as url:
        answer = post_batch(url, scene.connection_id, element("1", TEXT))
    assert answer.status_code == 200
    relay_all(migrated_server)
    drain(migrated_server, real_steps())
    digest = hashlib.sha256(TEXT.encode()).digest()
    found = findings(scene)
    assert [row[:3] for row in found] == [
        ("phone", "98765 43210", "+919876543210"),
        ("upi_id", "ravi@okaxis", "ravi@okaxis"),
    ]
    for _, raw, _, start, end, sha256, *_ in found:
        assert TEXT[start:end] == raw
        assert bytes(sha256) == digest
    statuses = [(job[0], job[1]) for job in jobs(scene)]
    assert statuses == [("COMPLETE", 1), ("QUEUED", 0)]  # Correlation waits for step 18.
    agents = [(agent, outcome) for agent, _, _, outcome, _ in runs(scene)]
    analysed = [("communication_analysis", "ok")] if mode == "ACTIVE" else []
    assert agents == [("extraction", "ok"), *analysed]


def test_labels_and_pages_are_kept(migrated_server: PostgresServer) -> None:
    scene = add_scene(migrated_server, mode="PAUSED")
    document = "First page\fI do not use 9000000001"
    add_event(scene, document, "document_uploaded", "investigator", "none", routed=False)
    relay_all(migrated_server)
    drain(migrated_server, real_steps())
    found = [(row[1], row[6], row[8]) for row in findings(scene)]
    assert found == [("9000000001", "negated", 2)]
    assert runs(scene)[0][0] == "document_analysis"


def test_findings_of_a_deleted_message_are_flagged_at_once(
    migrated_server: PostgresServer,
) -> None:
    scene = add_scene(migrated_server)
    add_event(scene, "call 9000000002", message_ref="m1")
    add_event(scene, None, "message_deleted", message_ref="m1", revision=2)
    relay_all(migrated_server)
    drain(migrated_server, real_steps())
    assert [(row[1], row[7]) for row in findings(scene)] == [("9000000002", True)]


def broken(function: Callable[[ExtractionRequest], Any]) -> TeamAgents:
    good = TEAM.extraction
    agent: Agent[ExtractionRequest, MentionsResult] = Agent(
        good.name, "broken", good.exchange, function
    )
    return TeamAgents(agent, TEAM.document, TEAM.communication)


def moved(request: ExtractionRequest) -> MentionsResult:
    result = TEAM.extraction.function(request)
    mention = result.mentions[0]
    return result.model_copy(update={"mentions": [mention.model_copy(update={"start": 0})]})


def huge(request: ExtractionRequest) -> MentionsResult:
    result = TEAM.extraction.function(request)
    return MentionsResult.model_construct(schema_version="1", mentions=result.mentions * 600)


def raising(request: ExtractionRequest) -> MentionsResult:
    raise RuntimeError(json.dumps(request.text))


@pytest.mark.parametrize(
    ("function", "outcome"),
    [(moved, "invalid_output"), (huge, "invalid_output"), (raising, "error")],
)
def test_a_bad_agent_stores_nothing(
    migrated_server: PostgresServer,
    function: Callable[[ExtractionRequest], MentionsResult],
    outcome: str,
) -> None:
    scene = add_scene(migrated_server, mode="PAUSED")
    add_event(scene, "number 9000000003")
    relay_all(migrated_server)
    drain(migrated_server, real_steps(broken(function)))
    assert findings(scene) == []
    assert [job[0] for job in jobs(scene)] == ["RETRY_WAIT"]
    assert [(run[3]) for run in runs(scene)] == [outcome]
