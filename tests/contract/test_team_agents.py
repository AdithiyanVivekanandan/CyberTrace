"""Every slot answers its contract's fixtures, and a function that breaks a contract is refused."""

import asyncio
import sys
from dataclasses import fields, replace
from types import ModuleType
from typing import Any

import pytest
from cybertrace_contracts.agents import ExtractionRequest, MentionsResult
from pydantic import ValidationError

from cybertrace.agents.check import RULES, problems, requests
from cybertrace.agents.port import Agent, AgentModel
from cybertrace.agents.team import Team, UnknownAgentError, build_team
from tests.integration.worker.harness import ScriptedModel

TEAM = build_team()


@pytest.mark.parametrize("name", [field.name for field in fields(Team)])
def test_the_stand_in_answers_every_fixture_request(name: str) -> None:
    agent: Agent[Any, Any] = getattr(TEAM, name)
    assert agent.name == name
    assert requests(name)
    assert asyncio.run(problems(agent, ScriptedModel())) == []


def moved(request: ExtractionRequest, model: AgentModel) -> MentionsResult:
    result = build_team().extraction.function(request, model)
    assert isinstance(result, MentionsResult)
    shifted = [m.model_copy(update={"start": m.start + 1}) for m in result.mentions]
    return result.model_copy(update={"mentions": shifted})


def test_an_agent_that_moves_a_span_is_refused() -> None:
    agent = replace(TEAM.extraction, function=moved)
    with_values = [r for r in requests("extraction") if asyncio.run(run_once(r)).mentions]
    assert with_values
    with pytest.raises(ValidationError):
        asyncio.run(agent.run(with_values[0], ScriptedModel(), RULES))


async def run_once(request: ExtractionRequest) -> MentionsResult:
    return (await TEAM.extraction.run(request, ScriptedModel(), RULES)).result


def test_a_member_function_is_plugged_in_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run(request: ExtractionRequest, model: AgentModel) -> MentionsResult:
        return MentionsResult(schema_version="1", mentions=[])

    module = ModuleType("member3")
    vars(module).update(VERSION="m3-2", run=run)
    monkeypatch.setitem(sys.modules, "member3", module)
    agent = build_team({"extraction": "member3:run"}).extraction
    assert (agent.name, agent.version, agent.function) == ("extraction", "m3-2", run)


@pytest.mark.parametrize(
    ("plugged", "error"),
    [
        ({"extracton": "member3:run"}, UnknownAgentError),
        ({"extraction": "no_such_module:run"}, ModuleNotFoundError),
    ],
)
def test_a_wrong_setting_stops_the_start(plugged: dict[str, str], error: type[Exception]) -> None:
    with pytest.raises(error):
        build_team(plugged)
