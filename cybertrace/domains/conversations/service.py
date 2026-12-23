"""The reply step: build the context, ask the model, apply policy and store the proposal."""

import json
from functools import partial
from uuid import UUID

from cybertrace_contracts.agents import ConversationRequest, ConversationResult, Summary, Turn
from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.agents.port import Agent
from cybertrace.db import audit
from cybertrace.domains.cases.rules import case_rules, environment
from cybertrace.domains.conversations import context, history, judge, policy, repo
from cybertrace.domains.conversations.history import Entry
from cybertrace.domains.conversations.repo import NewProposal, ThreadState
from cybertrace.evidence.reader import EvidenceReader
from cybertrace.gateway.client import Completer
from cybertrace.gateway.schemas import CaseRules
from cybertrace.worker.job import AgentRun, JobRun

EARLIER_REPLIES = 2


def inbound(entries: list[Entry]) -> list[UUID]:
    return [entry.event_id for entry in entries if entry.direction == "inbound"]


def waits_for_an_answer(entries: list[Entry], event_id: UUID) -> bool:
    """True if this event is the newest message of the participant."""
    messages = [entry for entry in history.said(entries) if entry.direction == "inbound"]
    return bool(messages) and messages[-1].event_id == event_id


async def state_of(connection: AsyncConnection, thread_id: UUID) -> ThreadState:
    """A job names a thread of its own case. If it is gone, the job fails."""
    if state := await repo.thread_state(connection, thread_id):
        return state
    raise LookupError("thread not found")


async def reply(
    reader: EvidenceReader,
    agent: Agent[ConversationRequest, ConversationResult],
    model: Completer,
    run: JobRun,
) -> None:
    async with run.read() as connection:
        state = await state_of(connection, run.thread_id)
        entries = await history.entries(connection, run.thread_id)
        answered = await repo.is_answered(connection, run.thread_id, run.event_id, state.epoch)
        found = await repo.observations(connection, [entry.event_id for entry in entries])
        rules = await case_rules(connection, run.case_id)
    if answered or not state.may_reply or not waits_for_an_answer(entries, run.event_id):
        async with run.commit():
            return
    window = context.window(entries)
    turns = await history.with_text(reader, run.case_id, history.said(entries), "context")
    summary, recent = context.build_turns(window, turns)
    request = ConversationRequest(
        schema_version="1",
        environment=environment(rules),
        objective=state.objective,
        persona=state.test_persona,
        summary=summary,
        turns=recent,
        observations=found,
    )
    result = await run.call_agent(
        agent.name, agent.version, partial(agent.run, request, model, rules)
    )
    verdict = await check(model, rules, result.result, state.allowed_actions, turns)
    async with run.commit() as connection:
        await repo.lock_thread(connection, run.thread_id)
        now = await state_of(connection, run.thread_id)
        latest = await history.entries(connection, run.thread_id)
        fresh = now.epoch == state.epoch and inbound(latest) == inbound(entries)
        await store(connection, run, result, now, window, summary, verdict, fresh)
        await result.record(connection)


def sent(turns: list[Turn]) -> str:
    """Our last replies, so that a request cut in two is seen as one."""
    ours = [turn.text for turn in turns if turn.speaker_role != "participant"]
    return " ".join(ours[-EARLIER_REPLIES:])


def newest_message(turns: list[Turn]) -> str:
    return next((t.text for t in reversed(turns) if t.speaker_role == "participant"), "")


async def check(
    model: Completer,
    rules: CaseRules,
    answer: ConversationResult,
    allowed: list[str],
    turns: list[Turn],
) -> policy.Verdict:
    """The rule filter first, then a second model call on any draft it did not already block."""
    earlier, incoming = sent(turns), newest_message(turns)
    verdict = policy.assess(answer.action, answer.draft, allowed, earlier, incoming)
    if answer.draft is None or verdict.status == "BLOCKED":
        return verdict
    second = await judge.judge(model, rules, answer.draft, earlier, incoming)
    return policy.stricter(verdict, second)


async def store(
    connection: AsyncConnection,
    run: JobRun,
    result: AgentRun[ConversationResult],
    state: ThreadState,
    window: context.Window,
    summary: Summary | None,
    verdict: policy.Verdict,
    fresh: bool,
) -> None:
    """A proposal that newer messages or a changed engagement overtook is stored as STALE."""
    answer = result.result
    status = verdict.status if fresh and state.may_reply else "STALE"
    summary_id = None
    if summary:
        summary_id = await repo.insert_summary(
            connection,
            run.case_id,
            run.thread_id,
            window.covered_event_ids,
            summary.text,
            result.run_id,
        )
    if status != "STALE":
        for replaced in await repo.stale_open_proposals(connection, run.thread_id):
            await announce(connection, run.case_id, replaced, "STALE")
    proposal = NewProposal(
        case_id=run.case_id,
        thread_id=run.thread_id,
        engagement_id=state.engagement_id,
        run_id=result.run_id,
        action=answer.action,
        reason_code=answer.reason_code,
        draft_text=answer.draft,
        timeline_version=state.timeline_version,
        context_event_ids=window.context_event_ids,
        summary_id=summary_id,
        epoch=state.epoch,
        status=status,
        policy_result=json.dumps(
            {
                "version": policy.POLICY_VERSION,
                "reasons": verdict.reasons,
                "judge_model": verdict.judge_model,
            }
        ),
    )
    proposal_id = await repo.insert_proposal(connection, proposal)
    await announce(connection, run.case_id, proposal_id, status)
    detail: dict[str, JsonValue] = {"status": status, "reasons": list(verdict.reasons)}
    await audit.log(connection, run.case_id, "proposal.created", "proposal", proposal_id, detail)


async def announce(
    connection: AsyncConnection, case_id: UUID, proposal_id: UUID, status: str
) -> None:
    held = status in ("NEEDS_REVIEW", "BLOCKED")
    await audit.emit(
        connection,
        case_id,
        "proposal.held" if held else "proposal.updated",
        {"proposal_id": str(proposal_id), "status": status},
    )
