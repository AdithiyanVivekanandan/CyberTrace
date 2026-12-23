"""Runs every agent on its contract fixtures. Run: make check-agents

Run it before plugging in a member's update. It uses CYBERTRACE_AGENTS and the model gateway.
"""

import asyncio
import json
import sys
from dataclasses import fields
from typing import Any

from cybertrace_contracts.registry import CONTRACTS, load_fixtures

from cybertrace.agents.port import Agent
from cybertrace.agents.team import Team, build_team
from cybertrace.core.config import WorkerSettings
from cybertrace.gateway.client import Completer, GatewayClient
from cybertrace.gateway.schemas import CaseRules

RULES = CaseRules(workspace="simulation", external_ai_allowed=False)


# Any: each agent has its own request and result types.
def requests(name: str) -> list[Any]:
    """The request of every valid example of the agent's contract."""
    examples = load_fixtures(name)["valid"]
    contract = CONTRACTS[name]
    return [vars(contract.model_validate_json(json.dumps(x["data"])))["request"] for x in examples]


async def problems(agent: Agent[Any, Any], model: Completer) -> list[str]:
    """One line for each fixture that the agent fails."""
    found = []
    for number, request in enumerate(requests(agent.name), start=1):
        try:
            await agent.run(request, model, RULES)
        except Exception as error:  # noqa: BLE001 - reporting whatever a member's code raises
            found.append(f"fixture {number}: {type(error).__name__}: {str(error)[:300]}")
    return found


async def check(team: Team, gateway_url: str) -> int:
    failed = 0
    async with GatewayClient(gateway_url) as model:
        for field in fields(team):
            agent = getattr(team, field.name)
            found = await problems(agent, model)
            failed += bool(found)
            lines = [f"{'FAIL' if found else 'ok'}  {agent.name} ({agent.version})", *found]
            sys.stdout.write("\n  ".join(lines) + "\n")
    return failed


def main() -> None:
    settings = WorkerSettings.load()
    sys.exit(asyncio.run(check(build_team(settings.agents), str(settings.gateway_url))) > 0)


if __name__ == "__main__":
    main()
