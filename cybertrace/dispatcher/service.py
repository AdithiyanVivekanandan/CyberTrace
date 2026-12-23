"""Sends one message in two steps, with no transaction open while the platform is called.

First, under the engagement lock: check the gate and the limits, store the intent in evidence_db
and move the dispatch to SUBMITTING with a lease. Then call the platform, store its answer and
record the outcome. An unclear outcome is UNKNOWN, holds the thread and is never sent again.
"""

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from cybertrace.capture import outbound, visits
from cybertrace.capture.repo import ConnectionInfo, RouteInfo
from cybertrace.connectors.base import Connector, ParsedEvent, SendResult, canonical
from cybertrace.connectors.registry import Connectors
from cybertrace.core.browser import VISIT_TIMEOUT_S, BrowserClient, Visit, VisitRequest
from cybertrace.core.logging import LogEvent
from cybertrace.db import audit
from cybertrace.db.errors import sqlstate
from cybertrace.db.logins import Database
from cybertrace.db.transactions import service_transaction
from cybertrace.dispatcher import repo
from cybertrace.dispatcher.repo import Pending, Submission, Target
from cybertrace.domains.cases.rules import case_rules
from cybertrace.domains.conversations import policy, threads

logger = logging.getLogger(__name__)
LEASE = timedelta(seconds=30)
SEND_TIMEOUT_S = 10.0
# A visit to a website takes far longer than a call to a platform.
VISIT_LEASE = timedelta(seconds=VISIT_TIMEOUT_S + 60)
# What an engagement must allow before anything is sent to a website.
WEB_SCOPE = {"web_form": "web_enquiry", "web_chat": "web_chat"}
BATCH = 20
WAITING = ("EVIDENCE_NOT_IN_CASE_DB", "RATE_LIMITED")  # These can pass. Nothing else can.
REWRITE = ("UNSEEN_EVENT", "EPOCH_CHANGED")
STATUS = {"accepted": "ACCEPTED", "failed": "FAILED", "unknown": "UNKNOWN"}


class DispatchEvent(LogEvent):
    SENT = "dispatcher.sent"
    FAILED = "dispatcher.failed"


@dataclass(frozen=True)
class Submitted:
    """A send that is committed as SUBMITTING. It must now be tried and recorded."""

    target: Target
    submission: Submission
    connector: Connector | None  # None for a website, which the browser visits.
    started: float


class Dispatcher:
    def __init__(
        self,
        engines: Mapping[Database, AsyncEngine],
        connectors: Connectors,
        lease: timedelta = LEASE,
        send_timeout_s: float = SEND_TIMEOUT_S,
        browser: BrowserClient | None = None,
    ) -> None:
        self.evidence = engines[Database.EVIDENCE]
        self.case = engines[Database.CASE]
        self.connectors = connectors
        self.lease = lease
        self.send_timeout_s = send_timeout_s
        self.browser = browser

    async def run_once(self) -> int:
        """Try everything that waits, and return how many sends were made."""
        async with service_transaction(self.case) as case:
            waiting = await repo.pending(case, BATCH)
        sent = 0
        for item in waiting:
            try:
                if submitted := await self.prepare(item):
                    await self.finish(submitted, await self.send(submitted))
                    sent += 1
            except Exception:
                logger.exception(DispatchEvent.FAILED, extra={"case_id": item.case_id})
        return sent

    async def prepare(self, item: Pending) -> Submitted | None:
        """One transaction. None if nothing may be sent now."""
        started = asyncio.get_running_loop().time()
        try:
            async with service_transaction(self.case, item.case_id) as case:
                await repo.lock_engagement(case, item.engagement_id)
                if item.proposal_id and not item.dispatch_id:
                    await repo.queue_proposal(case, item.proposal_id)
                target = await repo.lock_target(case, item)
                if target is None:
                    return None
                website = target.provider == "website"
                connector = None if website else self.open_connector(target)
                reason = await self.refusal(case, target) or await self.window_closed(
                    connector, target
                )
                ready = self.browser is not None if website else connector is not None
                if not ready or reason:
                    await self.hold_back(case, target, reason or "NO_CONNECTOR")
                    return None
                intent = await self.record_intent(target)
                lease = VISIT_LEASE if website else self.lease
                submission = await repo.start_submission(case, target, intent, lease)
                await announce(case, target, "SUBMITTING")
        except DBAPIError as error:
            if sqlstate(error) == "CT409":
                return None  # A command got there first. The next round says why.
            raise
        return Submitted(target, submission, connector, started)

    async def refusal(self, case: AsyncConnection, target: Target) -> str | None:
        """Why this must not be sent now, or None."""
        if (scope := WEB_SCOPE.get(target.kind)) and scope not in target.allowed_actions:
            return "NOT_ALLOWED"
        if target.origin == "ai" and target.proposal_id:
            inbound = await self.inbound_events(target)
            verdict = await repo.proposal_gate(case, target.proposal_id, inbound)
            if verdict != "OK":
                return verdict
            held = policy.held_for_person(target.allowed_actions)
            if held and not await repo.was_approved(case, target.proposal_id):
                return "NOT_ALLOWED"
        else:
            state = await repo.gate_state(case, target.engagement_id, target.thread_id)
            if state.epoch != target.epoch:
                return "EPOCH_CHANGED"
            usable = state.reply_allowed and state.route_active and not state.expired
            if not usable or state.consent_revoked or state.mode not in ("ACTIVE", "MANUAL"):
                return "ENGAGEMENT_NOT_ACTIVE"
        # The database stores the limit but does not check it. The engagement lock makes the
        # count safe with any number of dispatchers.
        if await repo.sends_in_last_hour(case, target.engagement_id) >= target.max_sends_per_hour:
            return "RATE_LIMITED"
        return "DISCONNECTED" if target.auth_state == "DISCONNECTED" else None

    async def inbound_events(self, target: Target) -> list[UUID]:
        """Every message that evidence_db has for this conversation, relayed or not."""
        async with self.evidence.begin() as evidence:
            result = await evidence.execute(
                text(
                    "SELECT event_id FROM capture.events WHERE connection_id = :connection_id"
                    " AND provider_thread_ref = :thread_ref AND case_id = :case_id"
                    " AND direction = 'inbound'"
                ),
                {
                    "connection_id": target.connection_id,
                    "thread_ref": target.provider_thread_ref,
                    "case_id": target.case_id,
                },
            )
            return list(result.scalars())

    async def window_closed(self, connector: Connector | None, target: Target) -> str | None:
        """Meta allows a reply only for a while after the participant's last message.

        The time of a message is the platform's, unless that is later than when we stored it.
        """
        if connector is None or connector.reply_window is None:
            return None
        async with self.evidence.begin() as evidence:
            last = await evidence.execute(
                text(
                    "SELECT max(least(provider_time, captured_at)) > now() - :window"
                    " FROM capture.events WHERE connection_id = :connection_id"
                    " AND provider_thread_ref = :thread_ref AND case_id = :case_id"
                    " AND direction = 'inbound' AND kind = 'message_received'"
                ),
                {
                    "window": connector.reply_window,
                    "connection_id": target.connection_id,
                    "thread_ref": target.provider_thread_ref,
                    "case_id": target.case_id,
                },
            )
            return None if last.scalar_one() else "REPLY_WINDOW_CLOSED"

    def open_connector(self, target: Target) -> Connector | None:
        return self.connectors.open(target.provider, target.secret_ref, target.account_ref)

    async def hold_back(self, case: AsyncConnection, target: Target, reason: str) -> None:
        if reason in WAITING:
            await repo.note_waiting(case, target.dispatch_id, reason)
            return
        await repo.cancel(case, target.dispatch_id, reason)
        await announce(case, target, "CANCELED")
        if target.proposal_id:
            status = "EXPIRED" if reason == "EXPIRED" else "STALE"
            await repo.close_proposal(case, target.proposal_id, status)
            await audit.emit(
                case,
                target.case_id,
                "proposal.updated",
                {"proposal_id": str(target.proposal_id), "status": status},
            )
            if reason in REWRITE:
                because = f"after:{target.proposal_id}"
                await threads.queue_reply(case, target.case_id, target.thread_id, because)
        detail: dict[str, JsonValue] = {"reason": reason}
        await audit.log(
            case, target.case_id, "dispatch.canceled", "dispatch", target.dispatch_id, detail
        )

    async def record_intent(self, target: Target) -> UUID:
        """What is about to be sent, stored before it is sent."""
        content = {"dispatch_id": str(target.dispatch_id), "text": target.content_text}
        return await self.record_evidence(
            target,
            "outbound_intent",
            f"dispatch:{target.dispatch_id}",
            "outbound",
            canonical(content),
            text=target.content_text,
        )

    async def record_evidence(
        self,
        target: Target,
        kind: str,
        key: str,
        direction: str,
        raw: bytes,
        message_ref: str | None = None,
        text: str | None = None,
    ) -> UUID:
        source, route = evidence_of(target)
        event = ParsedEvent.model_validate(
            {
                "kind": kind,
                "provider_event_id": key,
                "thread_ref": target.provider_thread_ref,
                "message_ref": message_ref,
                "text": text,
                "provider_time": None,
            }
        )
        origin = "bot" if target.origin == "ai" else "investigator"
        async with self.evidence.begin() as evidence:
            return await outbound.record(evidence, source, route, event, origin, direction, raw)

    async def send(self, submitted: Submitted) -> SendResult:
        """The one call that leaves this system: to a platform, or through the browser."""
        website = submitted.connector is None
        lease = VISIT_LEASE if website else self.lease
        timeout_s = VISIT_TIMEOUT_S + 5 if website else self.send_timeout_s
        elapsed = asyncio.get_running_loop().time() - submitted.started
        if elapsed + timeout_s >= lease.total_seconds():
            return SendResult("failed", b"", error_code="LEASE_TOO_SHORT")
        target = submitted.target
        try:
            async with asyncio.timeout(timeout_s + 10):
                if submitted.connector is None:
                    return await self.visit(target)
                return await submitted.connector.send(
                    target.provider_thread_ref, target.content_text, timeout_s
                )
        except Exception:
            logger.exception(DispatchEvent.FAILED, extra={"case_id": target.case_id})
            return SendResult("unknown", b"", error_code="SEND_ERROR")

    async def visit(self, target: Target) -> SendResult:
        """Have the browser send it, and store what the browser saw before the outcome."""
        if self.browser is None:
            raise AssertionError("a website is prepared only when there is a browser")
        async with service_transaction(self.case, target.case_id) as case:
            rules = await case_rules(case, target.case_id)
        found = await self.browser.visit(
            VisitRequest(
                dispatch_id=target.dispatch_id,
                origin=target.account_ref,
                url=target.provider_thread_ref,
                message=target.content_text,
                rules=rules,
            )
        )
        await self.record_visit(target, found)
        summary: dict[str, JsonValue] = {
            "reason": found.reason,
            "actions": [action.model_dump() for action in found.actions],
            "blocked": list(found.blocked),
        }
        message_ref = f"web:{target.dispatch_id}" if found.outcome == "accepted" else None
        return SendResult(
            found.outcome, canonical(summary), message_ref=message_ref, error_code=found.reason
        )

    async def record_visit(self, target: Target, found: Visit) -> None:
        source, route = evidence_of(target)
        async with self.evidence.begin() as evidence:
            await visits.record(
                evidence,
                source,
                route,
                target.provider_thread_ref,
                f"visit:{target.dispatch_id}",
                found,
            )

    async def finish(self, submitted: Submitted, result: SendResult) -> None:
        target, submission = submitted.target, submitted.submission
        answer = {
            "outcome": result.outcome,
            "http_status": result.http_status,
            "error_code": result.error_code,
            "response": result.response.decode(errors="replace"),
        }
        result_event = await self.record_evidence(
            target,
            "outbound_result",
            f"result:{submission.attempt_id}",
            "none",
            canonical(answer),
            message_ref=result.message_ref,
        )
        status = STATUS[result.outcome]
        async with service_transaction(self.case, target.case_id) as case:
            await repo.lock_engagement(case, target.engagement_id)
            ours = await repo.finish_dispatch(
                case, target.dispatch_id, submission.lease_token, status, result.message_ref
            )
            await repo.finish_attempt(
                case,
                submission.attempt_id,
                result.outcome,
                result.http_status,
                result.message_ref,
                result_event,
                result.error_code,
            )
            if ours:
                if status == "UNKNOWN":
                    await repo.hold_thread(case, target.thread_id)
                await announce(case, target, status)
                await repo.note_connection(case, target.connection_id, result.error_code)
                await repo.complete_pause(case, target.engagement_id)
            detail: dict[str, JsonValue] = {"outcome": result.outcome, "recorded": ours}
            await audit.log(
                case, target.case_id, "dispatch.sent", "dispatch", target.dispatch_id, detail
            )
        logger.info(DispatchEvent.SENT, extra={"case_id": target.case_id})


def evidence_of(target: Target) -> tuple[ConnectionInfo, RouteInfo]:
    """The connection and route that the evidence of a send belongs to."""
    source = ConnectionInfo(
        target.connection_id,
        target.tenant_id,
        target.provider,
        target.environment,
        target.receive_mode,
        target.auth_state,
        target.secret_ref,
        target.account_ref,
    )
    return source, RouteInfo(target.route_id, target.case_id, target.engagement_id)


async def announce(case: AsyncConnection, target: Target, status: str) -> None:
    await audit.emit(
        case,
        target.case_id,
        "dispatch.updated",
        {"dispatch_id": str(target.dispatch_id), "status": status},
    )
