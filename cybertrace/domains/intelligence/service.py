"""The extraction step: read the text, ask the agent, and store what it found."""

from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from functools import partial
from uuid import UUID

from cybertrace_contracts.agents import (
    DocumentRequest,
    DocumentResult,
    ExtractionRequest,
    Mention,
    MentionsResult,
    PageSpan,
    Turn,
)
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.db import audit, jobs
from cybertrace.domains.cases.rules import case_rules, environment
from cybertrace.domains.conversations import history
from cybertrace.domains.conversations import repo as conversations
from cybertrace.domains.intelligence import repo
from cybertrace.domains.intelligence.repo import SourceEvent
from cybertrace.evidence.reader import EvidenceReader
from cybertrace.worker.job import AgentRun, JobRun
from cybertrace.worker.tools import Tools

CONTEXT_TURNS = 10
Transaction = Callable[[], AbstractAsyncContextManager[AsyncConnection]]


def pages(content: str) -> list[PageSpan]:
    """A form feed starts a new page, as in the output of PDF text tools."""
    spans, start = [], 0
    for number, page in enumerate(content.split("\f")[:500], start=1):
        spans.append(PageSpan(page=number, start=start, end=start + len(page)))
        start += len(page) + 1
    return spans


async def extract(tools: Tools, run: JobRun, transaction: Transaction) -> None:
    """transaction is run.commit for an extraction job, and run.fenced before a reply."""
    async with run.read() as connection:
        source = await repo.source_event(connection, run.event_id)
        agent = tools.team.document_analysis if source.kind == "document" else tools.team.extraction
        processor = f"{agent.name}:{agent.version}"
        done = await repo.is_extracted(connection, source, processor)
    if done or source.text_sha256 is None:
        async with transaction():
            return
    found = await ask_agent(tools, run, source)
    async with transaction() as connection:
        await store(tools, run, connection, source, processor, found.run_id, found.result.mentions)
        await found.record(connection)


async def ask_agent(
    tools: Tools, run: JobRun, source: SourceEvent
) -> AgentRun[MentionsResult] | AgentRun[DocumentResult]:
    async with run.read() as connection:
        rules = await case_rules(connection, run.case_id)
    texts = await tools.reader.read_texts(run.case_id, [source.event_id], "extraction")
    content = texts[source.event_id] or ""
    common = {
        "schema_version": "1",
        "environment": environment(rules),
        "event_id": source.event_id,
        "event_revision": source.revision,
        "text": content,
        "text_sha256": (source.text_sha256 or b"").hex(),
    }
    if source.kind == "document":
        document = DocumentRequest.model_validate(common | {"pages": pages(content)})
        agent = tools.team.document_analysis
        return await run.call_agent(
            agent.name, agent.version, partial(agent.run, document, tools.model, rules)
        )
    speaker = "participant" if source.kind == "message" else "unknown"
    context = await earlier_turns(tools.reader, run, source)
    request = ExtractionRequest.model_validate(
        common | {"speaker_role": speaker, "context": context}
    )
    other = tools.team.extraction
    return await run.call_agent(
        other.name, other.version, partial(other.run, request, tools.model, rules)
    )


async def earlier_turns(reader: EvidenceReader, run: JobRun, source: SourceEvent) -> list[Turn]:
    """A few turns before the event, to understand its text."""
    if not source.thread_id:
        return []
    async with run.read() as connection:
        found = history.said(await history.entries(connection, source.thread_id))
    found = [entry for entry in found if entry.event_id != source.event_id]
    return await history.with_text(reader, run.case_id, found[-CONTEXT_TURNS:], "context")


async def store(
    tools: Tools,
    run: JobRun,
    connection: AsyncConnection,
    source: SourceEvent,
    processor: str,
    run_id: UUID,
    mentions: Sequence[Mention],
) -> None:
    """Extraction, findings, spans and the correlation job: all in the caller's transaction."""
    if source.thread_id:
        await conversations.lock_thread(connection, source.thread_id)
    case_id = run.case_id
    extraction_id = await repo.insert_extraction(
        connection, case_id, source, processor, run_id, len(mentions)
    )
    if extraction_id is None:
        return
    deleted_at = await tools.reader.deleted_at(source.event_id)
    for mention in mentions:
        observation_id = await repo.insert_observation(
            connection, case_id, extraction_id, source, mention, deleted_at
        )
        await audit.emit(
            connection,
            case_id,
            "observation.created",
            {"observation_id": str(observation_id), "review_state": "PENDING"},
        )
    if mentions:
        await jobs.enqueue(
            connection,
            case_id,
            "correlation",
            f"correlation:{extraction_id}",
            {"extraction_id": str(extraction_id)},
        )
    await audit.log(
        connection,
        case_id,
        "extraction.stored",
        "extraction",
        extraction_id,
        {"count": len(mentions)},
    )
