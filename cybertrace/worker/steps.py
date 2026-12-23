"""Which steps each job type runs. A type that is not listed here is left on the queue."""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial

from cybertrace_contracts.agents import CommunicationRequest

from cybertrace.agents.team import TeamAgents
from cybertrace.domains.conversations import history
from cybertrace.domains.conversations.service import reply
from cybertrace.domains.intelligence.service import extract
from cybertrace.evidence.reader import EvidenceReader
from cybertrace.gateway.client import Completer
from cybertrace.worker.failures import JobFailed
from cybertrace.worker.graph import Step
from cybertrace.worker.job import JobRun


@dataclass(frozen=True)
class Tools:
    reader: EvidenceReader
    team: TeamAgents
    model: Completer


async def extract_and_finish(tools: Tools, run: JobRun) -> None:
    await extract(tools.reader, tools.team, run, run.commit)


async def extract_first(tools: Tools, run: JobRun) -> None:
    await extract(tools.reader, tools.team, run, run.fenced)


async def analyse(tools: Tools, run: JobRun) -> None:
    """Behaviour patterns for the investigator. The reply does not depend on them."""
    async with run.read() as connection:
        found = await history.entries(connection, run.thread_id)
        workspace = await history.workspace(connection, run.case_id)
    turns = await history.with_text(
        tools.reader, run.case_id, history.said(found)[-50:], "analysis"
    )
    if not turns:
        return
    agent = tools.team.communication
    request = CommunicationRequest(
        schema_version="1",
        environment="simulated" if workspace == "simulation" else "authorized_test",
        turns=turns,
    )
    try:
        result = await run.call_agent(agent.name, agent.version, partial(agent.run, request))
    except JobFailed:
        return  # The call is recorded as failed, and the reply goes on.
    async with run.fenced() as connection:
        await result.record(connection)


async def answer(tools: Tools, run: JobRun) -> None:
    await reply(tools.reader, tools.model, run)


def build_steps(tools: Tools) -> dict[str, Sequence[Step]]:
    extraction: list[Step] = [partial(extract_and_finish, tools)]
    return {
        "extraction": extraction,
        "document_extraction": extraction,
        "conversation": [
            partial(extract_first, tools),
            partial(analyse, tools),
            partial(answer, tools),
        ],
    }
