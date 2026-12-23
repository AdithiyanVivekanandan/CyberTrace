import logging
from collections.abc import Mapping
from uuid import UUID, uuid4

from pydantic import JsonValue
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from cybertrace.connectors.base import status_of
from cybertrace.core.logging import LogEvent
from cybertrace.db import audit, jobs
from cybertrace.db.errors import sqlstate
from cybertrace.db.logins import Database
from cybertrace.db.transactions import service_transaction
from cybertrace.relay import repo
from cybertrace.relay.repo import CapturedEvent, MessageHistory, Routing, Thread

logger = logging.getLogger(__name__)
BATCH = 20
SWEEP_PAGE = 1_000
ALERT_AGAIN_MINUTES = 15


class RelayEvent(LogEvent):
    EVENT_FAILED = "relay.event_failed"
    EVENTS_LATE = "relay.events_late"
    QUEUED_AGAIN = "relay.queued_again"


class NotRelayedError(Exception):
    """This event cannot go to case_db as it is. The argument is a code, never content."""


class Relay:
    """Copies events one by one. A repeat is harmless, because the inbox key stops it.

    The two databases never share a transaction: case_db commits first, then the outbox.
    """

    def __init__(self, engines: Mapping[Database, AsyncEngine]) -> None:
        self.evidence = engines[Database.EVIDENCE]
        self.case = engines[Database.CASE]

    async def run_once(self) -> int:
        """Relay one batch and return its size. An event that fails does not stop the others."""
        token = uuid4()
        async with self.evidence.begin() as evidence:
            events = await repo.lease_events(evidence, token, BATCH)
        for event in events:
            try:
                await self.deliver(event)
            except (SQLAlchemyError, NotRelayedError) as error:
                logger.exception(RelayEvent.EVENT_FAILED, extra={"event_id": event.event_id})
                code = str(error) if isinstance(error, NotRelayedError) else sqlstate(error)
                async with self.evidence.begin() as evidence:
                    reason = code or type(error).__name__
                    await repo.mark_retry(evidence, event.event_id, token, reason)
            else:
                async with self.evidence.begin() as evidence:
                    await repo.mark_delivered(evidence, event.event_id, token)
        return len(events)

    async def deliver(self, event: CapturedEvent) -> None:
        if event.case_id is None:
            raise NotRelayedError("NO_CASE")
        async with self.evidence.begin() as evidence:
            history = await repo.message_history(evidence, event)
        async with service_transaction(self.case, event.case_id) as case:
            routing = await repo.find_routing(case, event.kind, event.origin)
            if routing is None:
                raise NotRelayedError("NOT_ROUTED")
            await record(case, event.case_id, event, history, routing)

    async def sweep(self) -> int:
        """Queue again every event that is marked as done but is not in case_db.

        It looks at all events, not only at those after the highest one that arrived.
        """
        found, after_seq = 0, 0
        while True:
            async with self.evidence.begin() as evidence:
                page = await repo.events_marked_done(evidence, after_seq, SWEEP_PAGE)
            if not page:
                return found
            sequences, tenant_ids, event_ids = (list(column) for column in zip(*page, strict=True))
            async with service_transaction(self.case) as case:
                missing = await repo.missing_events(case, tenant_ids, event_ids)
            if missing:
                async with self.evidence.begin() as evidence:
                    await repo.queue_again(evidence, missing)
                logger.warning(RelayEvent.QUEUED_AGAIN, extra={"count": len(missing)})
            found += len(missing)
            after_seq = sequences[-1]

    async def alert_late_events(self) -> None:
        async with self.evidence.begin() as evidence:
            late = await repo.cases_with_late_events(evidence)
        for case_id, count in late:
            logger.error(RelayEvent.EVENTS_LATE, extra={"case_id": case_id, "count": count})
            if case_id is not None:
                async with service_transaction(self.case, case_id) as case:
                    await audit.alert(case, case_id, "relay_delayed", ALERT_AGAIN_MINUTES)


async def record(
    case: AsyncConnection,
    case_id: UUID,
    event: CapturedEvent,
    history: MessageHistory,
    routing: Routing,
) -> None:
    """Write everything that follows from one event, or nothing if it arrived before."""
    if event.kind == "delivery_status" and event.engagement_id:
        # Before the thread's lock, in the same order as the dispatcher.
        await repo.lock_engagement(case, event.engagement_id)
    thread = await repo.lock_thread(case, event) if event.route_id else None
    thread_id = thread.thread_id if thread else None
    if not await repo.insert_inbox(case, event, thread_id):
        return
    if thread and event.kind == "delivery_status":
        await apply_status(case, case_id, event, thread)
    may_converse = False
    if thread and event.direction != "none":
        may_converse = await add_turn(case, event, thread, history, routing)
    await apply_deletion(case, case_id, event, thread, history, routing)
    job_type = choose_job(routing, may_converse, event.text_sha256 is not None)
    if job_type:
        # The key depends only on the event, so a repeat cannot create a second job.
        payload: dict[str, str | None] = {
            "event_id": str(event.event_id),
            "thread_id": str(thread_id) if thread_id else None,
        }
        await jobs.enqueue(case, case_id, job_type, f"{job_type}:{event.event_id}", payload)
    detail: dict[str, JsonValue] = {"kind": event.kind, "origin": event.origin, "job": job_type}
    await audit.log(case, case_id, "event.relayed", "event", event.event_id, detail)
    reference: dict[str, JsonValue] = {
        "event_id": str(event.event_id),
        "thread_id": str(thread_id) if thread_id else None,
    }
    await audit.emit(case, case_id, "message.captured", reference)


async def apply_status(
    case: AsyncConnection, case_id: UUID, event: CapturedEvent, thread: Thread
) -> None:
    """Record that a sent message was delivered, read or lost after all.

    A status can arrive before the send call has returned. Then the event waits for the next try.
    """
    status = status_of(event.provider_event_id).upper()
    if status == "SENT":
        return  # ACCEPTED says this already.
    dispatch_id = await repo.find_dispatch(case, thread.thread_id, event.provider_message_ref)
    if dispatch_id is None:
        if await repo.is_sending(case, thread.thread_id):
            raise NotRelayedError("SEND_NOT_FINISHED")
        return  # Not a message that we sent.
    await repo.insert_delivery_event(case, case_id, dispatch_id, status, event)
    if await repo.advance_dispatch(case, dispatch_id, status):
        payload: dict[str, JsonValue] = {"dispatch_id": str(dispatch_id), "status": status}
        await audit.emit(case, case_id, "dispatch.updated", payload)


async def add_turn(
    case: AsyncConnection,
    event: CapturedEvent,
    thread: Thread,
    history: MessageHistory,
    routing: Routing,
) -> bool:
    """Add the turn, and say whether this event should start a conversation job."""
    revisions = await repo.turns_of(case, history) if event.direction == "inbound" else []
    earlier = [turn.turn_id for turn in revisions if turn.revision < event.revision]
    outdated = any(turn.revision > event.revision for turn in revisions)
    author_id = None
    if event.direction == "inbound":
        author_id = await repo.find_author(case, event)
        await repo.note_inbound(case, event)
    await repo.insert_turn(
        case, event, thread.thread_id, author_id, earlier[-1] if earlier else None
    )
    if outdated or not thread.may_reply:
        return False
    if routing.conversation == "reevaluate_if_latest":
        return await repo.is_latest(case, thread.thread_id, history)
    return routing.conversation == "run"


async def apply_deletion(
    case: AsyncConnection,
    case_id: UUID,
    event: CapturedEvent,
    thread: Thread | None,
    history: MessageHistory,
    routing: Routing,
) -> None:
    if thread and routing.conversation == "invalidate_drafts":
        for proposal_id in await repo.invalidate_drafts(case, thread.thread_id):
            payload: dict[str, JsonValue] = {"proposal_id": str(proposal_id), "status": "STALE"}
            await audit.emit(case, case_id, "proposal.updated", payload)
    if routing.extraction == "flag_findings":
        flagged = await repo.flag_findings(case, history, event.captured_at)
        if flagged:
            detail: dict[str, JsonValue] = {"count": flagged}
            await audit.log(case, case_id, "findings.flagged", "event", event.event_id, detail)
            await audit.emit(case, case_id, "alert", {"code": "finding_source_deleted"})


def choose_job(routing: Routing, may_converse: bool, has_text: bool) -> str | None:
    """At most one job. A conversation job extracts first, so it replaces the extraction job."""
    if may_converse:
        return "conversation"
    if routing.extraction in ("run", "reprocess_revision"):
        return routing.extraction_job
    return routing.extraction_job if routing.extraction == "if_supported" and has_text else None
