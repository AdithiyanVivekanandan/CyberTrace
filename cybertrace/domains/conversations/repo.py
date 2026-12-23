"""The SQL of threads, proposals and summaries."""

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from cybertrace_contracts.agents import Observation
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

PROPOSAL_LIFETIME = timedelta(minutes=30)
MAX_OBSERVATIONS = 200


@dataclass(frozen=True)
class ThreadState:
    engagement_id: UUID
    automation_hold: bool
    timeline_version: int
    mode: str
    reply_allowed: bool
    unexpired: bool
    epoch: int
    objective: str
    test_persona: str | None
    allowed_actions: list[str]

    @property
    def may_reply(self) -> bool:
        return (
            self.mode == "ACTIVE"
            and self.reply_allowed
            and self.unexpired
            and not self.automation_hold
        )


async def thread_state(connection: AsyncConnection, thread_id: UUID) -> ThreadState | None:
    result = await connection.execute(
        text(
            "SELECT t.engagement_id, t.automation_hold, t.timeline_version, e.mode,"
            " e.reply_allowed, e.expires_at > now() AS unexpired, e.epoch, e.objective,"
            " e.test_persona, e.allowed_actions FROM chat.threads t"
            " JOIN control.engagements e ON e.engagement_id = t.engagement_id"
            " WHERE t.thread_id = :thread_id"
        ),
        {"thread_id": thread_id},
    )
    row = result.mappings().first()
    return ThreadState(**row) if row else None


async def threads_of(connection: AsyncConnection, engagement_id: UUID) -> list[UUID]:
    result = await connection.execute(
        text(
            "SELECT thread_id FROM chat.threads WHERE engagement_id = :engagement_id"
            " ORDER BY thread_id"
        ),
        {"engagement_id": engagement_id},
    )
    return list(result.scalars())


async def observations(connection: AsyncConnection, event_ids: list[UUID]) -> list[Observation]:
    """Current findings whose text is in one of these events, oldest first."""
    result = await connection.execute(
        text(
            "SELECT o.observation_id, o.about_account_id AS account_id, o.obs_type, o.raw_value,"
            " o.normalized_value, o.claim_type, o.polarity, o.speaker_role"
            " FROM intel.observations o WHERE o.review_state NOT IN ('REJECTED', 'SUPERSEDED')"
            " AND EXISTS (SELECT 1 FROM intel.observation_sources s"
            " WHERE s.observation_id = o.observation_id"
            " AND s.event_id = ANY(CAST(:events AS uuid[])))"
            " ORDER BY o.created_at DESC, o.observation_id LIMIT :limit"
        ),
        {"events": event_ids, "limit": MAX_OBSERVATIONS},
    )
    return [Observation(**row) for row in result.mappings()][::-1]


async def is_answered(
    connection: AsyncConnection, thread_id: UUID, event_id: UUID, epoch: int
) -> bool:
    """A proposal from before a pause or resume answers nothing, as it can no longer be sent."""
    result = await connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM chat.proposals WHERE thread_id = :thread_id"
            " AND epoch = :epoch AND status <> 'STALE' AND :event_id = ANY(context_event_ids))"
        ),
        {"thread_id": thread_id, "event_id": event_id, "epoch": epoch},
    )
    return bool(result.scalar_one())


async def stale_open_proposals(connection: AsyncConnection, thread_id: UUID) -> list[UUID]:
    """A newer proposal replaces every one that has no dispatch yet."""
    result = await connection.execute(
        text(
            "UPDATE chat.proposals p SET status = 'STALE' WHERE p.thread_id = :thread_id"
            " AND p.status IN ('DRAFT', 'NEEDS_REVIEW', 'ALLOWED')"
            " AND NOT EXISTS (SELECT 1 FROM chat.dispatches d"
            " WHERE d.proposal_id = p.proposal_id) RETURNING p.proposal_id"
        ),
        {"thread_id": thread_id},
    )
    return list(result.scalars())


async def insert_summary(
    connection: AsyncConnection,
    case_id: UUID,
    thread_id: UUID,
    covered: list[UUID],
    content: str,
    run_id: UUID,
) -> UUID:
    summary_id = uuid4()
    await connection.execute(
        text(
            "INSERT INTO chat.summaries (summary_id, case_id, thread_id, covered_event_ids,"
            " summary_text, run_id) VALUES (:summary_id, :case_id, :thread_id,"
            " CAST(:covered AS uuid[]), :content, :run_id)"
        ),
        {
            "summary_id": summary_id,
            "case_id": case_id,
            "thread_id": thread_id,
            "covered": covered,
            "content": content,
            "run_id": run_id,
        },
    )
    return summary_id


@dataclass(frozen=True)
class NewProposal:
    case_id: UUID
    thread_id: UUID
    engagement_id: UUID
    run_id: UUID
    action: str
    reason_code: str
    draft_text: str | None
    timeline_version: int
    context_event_ids: list[UUID]
    summary_id: UUID | None
    epoch: int
    status: str
    policy_result: str


async def insert_proposal(connection: AsyncConnection, proposal: NewProposal) -> UUID:
    proposal_id = uuid4()
    await connection.execute(
        text(
            "INSERT INTO chat.proposals (proposal_id, case_id, thread_id, engagement_id, run_id,"
            " action, reason_code, draft_text, draft_sha256, based_on_timeline_version,"
            " context_event_ids, summary_id, epoch, status, policy_result, expires_at)"
            " VALUES (:proposal_id, :case_id, :thread_id, :engagement_id, :run_id, :action,"
            " :reason_code, CAST(:draft_text AS text),"
            " sha256(convert_to(CAST(:draft_text AS text), 'UTF8')), :timeline_version,"
            " CAST(:context_event_ids AS uuid[]), :summary_id, :epoch, :status,"
            " CAST(:policy_result AS jsonb), now() + :lifetime)"
        ),
        vars(proposal) | {"proposal_id": proposal_id, "lifetime": PROPOSAL_LIFETIME},
    )
    return proposal_id


async def lock_thread(connection: AsyncConnection, thread_id: UUID) -> None:
    """The relay takes this lock too, so no message can arrive while a result is written."""
    await connection.execute(
        text("SELECT 1 FROM chat.threads WHERE thread_id = :thread_id FOR UPDATE"),
        {"thread_id": thread_id},
    )


async def open_thread(connection: AsyncConnection, route_id: UUID) -> None:
    await connection.execute(text("SELECT chat.open_thread(:route_id)"), {"route_id": route_id})
