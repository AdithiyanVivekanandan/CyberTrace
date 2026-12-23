"""Every plugged-in agent answers the contract fixtures. An update that does not is refused here."""

import asyncio
import json
from typing import Any

import pytest
from cybertrace_contracts.agents import ExtractionRequest, MentionsResult
from cybertrace_contracts.registry import CONTRACTS, load_fixtures
from pydantic import ValidationError

from cybertrace.agents.team import TEAM, Agent

AGENTS = [TEAM.extraction, TEAM.document, TEAM.communication]


# Any: each agent has its own request type.
def requests(name: str) -> list[Any]:
    found = []
    for example in load_fixtures(name)["valid"]:
        exchange = CONTRACTS[name].model_validate_json(json.dumps(example["data"]))
        found.append(vars(exchange)["request"])
    return found


@pytest.mark.parametrize("agent", AGENTS, ids=lambda agent: agent.name)
def test_the_agent_answers_every_fixture_request(agent: Agent) -> None:  # type: ignore[type-arg]
    for request in requests(agent.name):
        checked = asyncio.run(agent.run(request))
        assert checked.model_name == agent.version


def test_an_agent_that_moves_a_span_is_refused() -> None:
    good = TEAM.extraction

    def moved(request: ExtractionRequest) -> MentionsResult:
        result = good.function(request)
        shifted = [m.model_copy(update={"start": m.start + 1}) for m in result.mentions]
        return result.model_copy(update={"mentions": shifted})

    agent = Agent(good.name, "moved", good.exchange, moved)
    with_values = [r for r in requests("extraction") if good.function(r).mentions]
    assert with_values
    with pytest.raises(ValidationError):
        asyncio.run(agent.run(with_values[0]))
