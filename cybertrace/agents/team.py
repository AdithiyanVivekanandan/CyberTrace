"""Where the agents of Members 2 and 3 are plugged in, and how their answers are checked.

Replace a function here when a member delivers theirs. `tests/contract/test_team_agents.py` then
has to pass before the change can reach a demo.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from cybertrace_contracts.agents import (
    CommunicationExchange,
    CommunicationRequest,
    CommunicationResult,
    DocumentExchange,
    DocumentRequest,
    DocumentResult,
    ExtractionExchange,
    ExtractionRequest,
    MentionsResult,
)
from pydantic import BaseModel

from cybertrace.agents import rules
from cybertrace.gateway.client import Checked


@dataclass(frozen=True)
class Agent[Request: BaseModel, Result: BaseModel]:
    name: str  # As work.agent_runs knows it.
    version: str
    exchange: type[BaseModel]
    function: Callable[[Request], Result]

    async def run(self, request: Request) -> Checked[Result]:
        """In a thread, so that a slow agent cannot stop the heartbeat. Nothing is trusted."""
        result = await asyncio.to_thread(self.function, request)
        checked = self.exchange.model_validate({"request": request, "result": result.model_dump()})
        return Checked(result=vars(checked)["result"], model_name=self.version, repaired=False)


@dataclass(frozen=True)
class TeamAgents:
    extraction: Agent[ExtractionRequest, MentionsResult]
    document: Agent[DocumentRequest, DocumentResult]
    communication: Agent[CommunicationRequest, CommunicationResult]


TEAM = TeamAgents(
    Agent("extraction", "rules-1", ExtractionExchange, rules.extract),
    Agent("document_analysis", "rules-1", DocumentExchange, rules.analyse_document),
    Agent("communication_analysis", "rules-1", CommunicationExchange, rules.analyse),
)
