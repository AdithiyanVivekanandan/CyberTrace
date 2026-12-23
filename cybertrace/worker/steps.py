"""Which steps each job type runs. A type that is not listed here is left on the queue."""

from collections.abc import Sequence
from functools import partial

from cybertrace_contracts.agents import CommunicationRequest

from cybertrace.domains.cases.rules import case_rules, environment
from cybertrace.domains.conversations import history
from cybertrace.domains.conversations.service import reply
from cybertrace.domains.intelligence.correlate import correlate
from cybertrace.domains.intelligence.service import extract
from cybertrace.domains.reports import service as reports
from cybertrace.domains.sources import service as sources
from cybertrace.worker.failures import JobFailed
from cybertrace.worker.graph import Step
from cybertrace.worker.job import JobRun
from cybertrace.worker.tools import Tools


async def extract_and_finish(tools: Tools, run: JobRun) -> None:
    await extract(tools, run, run.commit)


async def extract_first(tools: Tools, run: JobRun) -> None:
    await extract(tools, run, run.fenced)


async def analyse(tools: Tools, run: JobRun) -> None:
    """Behaviour patterns for the investigator. The reply does not depend on them."""
    async with run.read() as connection:
        found = await history.entries(connection, run.thread_id)
        rules = await case_rules(connection, run.case_id)
    recent = history.said(found)[-50:]
    turns = await history.with_text(tools.reader, run.case_id, recent, "analysis")
    if not turns:
        return
    agent = tools.team.communication_analysis
    request = CommunicationRequest(schema_version="1", environment=environment(rules), turns=turns)
    try:
        result = await run.call_agent(
            agent.name, agent.version, partial(agent.run, request, tools.model, rules)
        )
    except JobFailed:
        return  # The call is recorded as failed, and the reply goes on.
    async with run.fenced() as connection:
        await result.record(connection)


async def answer(tools: Tools, run: JobRun) -> None:
    await reply(tools.reader, tools.team.conversation, tools.model, run)


def build_steps(tools: Tools) -> dict[str, Sequence[Step]]:
    extraction: list[Step] = [partial(extract_and_finish, tools)]
    fetching: dict[str, Sequence[Step]] = {}
    if tools.intake:  # Without intake, these jobs stay on the queue.
        fetching["source_fetch"] = [partial(sources.fetch, tools.intake)]
    return fetching | {
        "extraction": extraction,
        "document_extraction": extraction,
        "correlation": [partial(correlate, tools)],
        "profile": [partial(reports.take_snapshot, tools)],
        "report": [partial(reports.write_report, tools)],
        "conversation": [
            partial(extract_first, tools),
            partial(analyse, tools),
            partial(answer, tools),
        ],
    }
