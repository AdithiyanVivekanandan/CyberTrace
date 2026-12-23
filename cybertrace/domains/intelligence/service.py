"""The extraction step: read the text, ask the agent, and store what it found."""

from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from functools import partial
from uuid import UUID

from cybertrace_contracts.agents import (
    CollectionRequest,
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
from cybertrace.domains.sources import service as sources
from cybertrace.domains.sources.schemas import Source
from cybertrace.evidence.reader import EvidenceReader
from cybertrace.worker.failures import JobFailed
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
    if source.kind == "document" and source.text_sha256 is None:
        source = await uploaded_text(tools, run, source)
    page = await page_source(tools, run, source) if source.kind == "web_page" else None
    processor = processor_of(tools, source, page)
    async with run.read() as connection:
        done = await repo.is_extracted(connection, source, processor)
    revoked = page is not None and page.revoked_at is not None  # Then no agent sees the page.
    if done or revoked or source.text_sha256 is None:
        async with transaction():
            return
    found = await ask_agent(tools, run, source, page)
    async with transaction() as connection:
        await store(tools, run, connection, source, processor, found.run_id, found.result.mentions)
        await found.record(connection)


def processor_of(tools: Tools, source: SourceEvent, page: Source | None) -> str:
    """The agent that reads this source, and its version."""
    if source.kind == "document":
        return tools.team.document_analysis.processor
    return tools.team.collection.processor if page else tools.team.extraction.processor


async def uploaded_text(tools: Tools, run: JobRun, source: SourceEvent) -> SourceEvent:
    """The job of an upload starts from the file. Its text is the next revision of the event."""
    event_id = await tools.reader.text_of_upload(source.event_id)
    if event_id is None:
        return source  # The file could not be read, so there is nothing to extract.
    async with run.read() as connection:
        if not await repo.has_arrived(connection, event_id):
            raise JobFailed("TEXT_NOT_RELAYED")  # The relay brings it in a moment.
        found = await repo.source_event(connection, event_id)
    return replace(found, revision=2)


async def page_source(tools: Tools, run: JobRun, source: SourceEvent) -> Source | None:
    """The approved source that a fetched page came from."""
    reference = await tools.reader.message_ref(source.event_id)
    if reference is None:
        return None
    async with run.read() as connection:
        return await sources.find(connection, run.case_id, UUID(reference))


async def ask_agent(
    tools: Tools, run: JobRun, source: SourceEvent, page: Source | None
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
    if page:
        collected = CollectionRequest.model_validate(
            common | {"source_id": page.source_id, "source_url": page.url}
        )
        collector = tools.team.collection
        return await run.call_agent(
            collector.name, collector.version, partial(collector.run, collected, tools.model, rules)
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
