"""The SQL of sending. Every function runs inside the caller's case transaction."""

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


@dataclass(frozen=True)
class Pending:
    """An allowed proposal without a dispatch yet, or a queued dispatch."""

    case_id: UUID
    engagement_id: UUID
    proposal_id: UUID | None
    dispatch_id: UUID | None


@dataclass(frozen=True)
class Target:
    """A queued dispatch with everything needed to decide about it and to send it."""

    dispatch_id: UUID
    proposal_id: UUID | None
    case_id: UUID
    thread_id: UUID
    engagement_id: UUID
    origin: str
    content_text: str
    epoch: int
    route_id: UUID
    connection_id: UUID
    provider_thread_ref: str
    allowed_actions: list[str]
    max_sends_per_hour: int
    tenant_id: UUID
    provider: str
    environment: str
    receive_mode: str
    auth_state: str
    secret_ref: str | None
    account_ref: str
    kind: str


async def pending(connection: AsyncConnection, limit: int) -> list[Pending]:
    result = await connection.execute(
        text("SELECT * FROM chat.pending_sends(:limit)"), {"limit": limit}
    )
    return [Pending(**row) for row in result.mappings()]


async def lock_engagement(connection: AsyncConnection, engagement_id: UUID) -> None:
    """Pause, takeover, terminate and consent revocation take the same lock."""
    await connection.execute(
        text("SELECT control.engagement_lock(:engagement_id)"), {"engagement_id": engagement_id}
    )


async def queue_proposal(connection: AsyncConnection, proposal_id: UUID) -> None:
    """One dispatch per proposal, with the proposal's ID.

    If this transaction is lost after the intent is stored, the next try uses the same ID, so it
    finds that record and does not write a second one.
    """
    await connection.execute(
        text(
            "INSERT INTO chat.dispatches (dispatch_id, action_id, case_id, thread_id,"
            " engagement_id, proposal_id, kind, origin, content_text, content_sha256, epoch)"
            " SELECT p.proposal_id, p.proposal_id, p.case_id, p.thread_id, p.engagement_id,"
            " p.proposal_id, CASE c.provider WHEN 'website' THEN 'web_chat' ELSE 'chat_message'"
            " END, 'ai', p.draft_text, p.draft_sha256, p.epoch FROM chat.proposals p"
            " JOIN chat.threads t ON t.thread_id = p.thread_id"
            " JOIN channel.connections c ON c.connection_id = t.connection_id"
            " WHERE p.proposal_id = :proposal_id AND p.status = 'ALLOWED' AND p.action = 'draft'"
            " ON CONFLICT (action_id) DO NOTHING"
        ),
        {"proposal_id": proposal_id},
    )


async def lock_target(connection: AsyncConnection, item: Pending) -> Target | None:
    """None if it is no longer queued, or another dispatcher holds it."""
    result = await connection.execute(
        text(
            "SELECT d.dispatch_id, d.proposal_id, d.case_id, d.thread_id, d.engagement_id,"
            " d.origin, d.content_text, d.epoch, t.route_id, t.connection_id,"
            " t.provider_thread_ref, e.allowed_actions, e.max_sends_per_hour, c.tenant_id,"
            " c.provider, c.environment, c.receive_mode, c.auth_state, c.secret_ref,"
            " c.account_ref, d.kind"
            " FROM chat.dispatches d"
            " JOIN chat.threads t ON t.thread_id = d.thread_id"
            " JOIN control.engagements e ON e.engagement_id = d.engagement_id"
            " JOIN channel.connections c ON c.connection_id = t.connection_id"
            " WHERE (d.dispatch_id = CAST(:dispatch_id AS uuid)"
            " OR d.proposal_id = CAST(:proposal_id AS uuid))"
            " AND d.status = 'QUEUED' FOR UPDATE OF d SKIP LOCKED"
        ),
        {"dispatch_id": item.dispatch_id, "proposal_id": item.proposal_id},
    )
    row = result.mappings().first()
    return Target(**row) if row else None


async def proposal_gate(connection: AsyncConnection, proposal_id: UUID, inbound: list[UUID]) -> str:
    result = await connection.execute(
        text("SELECT chat.proposal_gate(:proposal_id, CAST(:inbound AS uuid[]))"),
        {"proposal_id": proposal_id, "inbound": inbound},
    )
    return str(result.scalar_one())


@dataclass(frozen=True)
class GateState:
    mode: str
    epoch: int
    reply_allowed: bool
    expired: bool
    consent_revoked: bool
    route_active: bool
    thread_held: bool


async def gate_state(
    connection: AsyncConnection, engagement_id: UUID, thread_id: UUID
) -> GateState:
    result = await connection.execute(
        text("SELECT * FROM control.send_gate_state(:engagement_id, :thread_id)"),
        {"engagement_id": engagement_id, "thread_id": thread_id},
    )
    return GateState(**result.mappings().one())


async def was_approved(connection: AsyncConnection, proposal_id: UUID) -> bool:
    result = await connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM chat.proposal_reviews"
            " WHERE proposal_id = :proposal_id AND decision = 'approve')"
        ),
        {"proposal_id": proposal_id},
    )
    return bool(result.scalar_one())


async def sends_in_last_hour(connection: AsyncConnection, engagement_id: UUID) -> int:
    """Sends that happened, may have happened or are under way. Refused ones do not count."""
    result = await connection.execute(
        text(
            "SELECT count(*) FROM chat.dispatch_attempts a"
            " JOIN chat.dispatches d ON d.dispatch_id = a.dispatch_id"
            " WHERE d.engagement_id = :engagement_id"
            " AND a.started_at > now() - interval '1 hour'"
            " AND a.outcome IS DISTINCT FROM 'failed'"
        ),
        {"engagement_id": engagement_id},
    )
    return int(result.scalar_one())


async def note_waiting(connection: AsyncConnection, dispatch_id: UUID, reason: str) -> None:
    """It stays queued, with the reason visible, and goes to the back of the line."""
    await connection.execute(
        text("UPDATE chat.dispatches SET reconcile_note = :reason WHERE dispatch_id = :id"),
        {"id": dispatch_id, "reason": reason},
    )


async def cancel(connection: AsyncConnection, dispatch_id: UUID, reason: str) -> None:
    await connection.execute(
        text(
            "UPDATE chat.dispatches SET status = 'CANCELED', reconcile_note = :reason"
            " WHERE dispatch_id = :id"
        ),
        {"id": dispatch_id, "reason": reason},
    )


async def close_proposal(connection: AsyncConnection, proposal_id: UUID, status: str) -> None:
    await connection.execute(
        text("UPDATE chat.proposals SET status = :status WHERE proposal_id = :id"),
        {"id": proposal_id, "status": status},
    )


@dataclass(frozen=True)
class Submission:
    lease_token: UUID
    attempt_id: UUID


async def start_submission(
    connection: AsyncConnection, target: Target, intent_event_id: UUID, lease: timedelta
) -> Submission:
    """QUEUED to PREPARED to SUBMITTING. The database checks the gate again: CT409 if closed."""
    submission = Submission(uuid4(), uuid4())
    values = {
        "id": target.dispatch_id,
        "case_id": target.case_id,
        "intent": intent_event_id,
        "token": submission.lease_token,
        "attempt_id": submission.attempt_id,
        "lease": lease,
    }
    for statement in (
        "UPDATE chat.dispatches SET status = 'PREPARED', intent_event_id = :intent,"
        " reconcile_note = NULL WHERE dispatch_id = :id",
        "UPDATE chat.dispatches SET status = 'SUBMITTING', lease_token = :token,"
        " lease_until = now() + :lease WHERE dispatch_id = :id",
        "INSERT INTO chat.dispatch_attempts (attempt_id, case_id, dispatch_id, attempt_no,"
        " lease_token) SELECT :attempt_id, :case_id, :id, coalesce(max(attempt_no), 0) + 1,"
        " :token FROM chat.dispatch_attempts WHERE dispatch_id = :id",
    ):
        await connection.execute(text(statement), values)
    return submission


async def finish_dispatch(
    connection: AsyncConnection,
    dispatch_id: UUID,
    lease_token: UUID,
    status: str,
    message_ref: str | None,
) -> bool:
    """False if the lease is lost. Then only the attempt may be recorded."""
    result = await connection.execute(
        text(
            "UPDATE chat.dispatches SET status = :status, provider_message_ref = :message_ref"
            " WHERE dispatch_id = :id AND lease_token = :token AND status = 'SUBMITTING'"
            " AND lease_until > now() RETURNING dispatch_id"
        ),
        {"id": dispatch_id, "token": lease_token, "status": status, "message_ref": message_ref},
    )
    return result.first() is not None


async def finish_attempt(
    connection: AsyncConnection,
    attempt_id: UUID,
    outcome: str,
    http_status: int | None,
    message_ref: str | None,
    result_event_id: UUID,
    error_code: str | None,
) -> None:
    await connection.execute(
        text(
            "UPDATE chat.dispatch_attempts SET finished_at = now(), outcome = :outcome,"
            " http_status = :http_status, provider_message_ref = :message_ref,"
            " result_event_id = :result_event_id, error_code = :error_code"
            " WHERE attempt_id = :id"
        ),
        {
            "id": attempt_id,
            "outcome": outcome,
            "http_status": http_status,
            "message_ref": message_ref,
            "result_event_id": result_event_id,
            "error_code": error_code,
        },
    )


async def hold_thread(connection: AsyncConnection, thread_id: UUID) -> None:
    await connection.execute(
        text(
            "UPDATE chat.threads SET automation_hold = true,"
            " hold_reason = 'dispatch outcome unknown' WHERE thread_id = :id"
        ),
        {"id": thread_id},
    )


async def note_connection(
    connection: AsyncConnection, connection_id: UUID, error_code: str | None
) -> None:
    await connection.execute(
        text(
            "UPDATE channel.connections SET last_error = CAST(:error AS text),"
            " last_outbound_at = CASE WHEN CAST(:error AS text) IS NULL THEN now()"
            " ELSE last_outbound_at END WHERE connection_id = :id"
        ),
        {"id": connection_id, "error": error_code},
    )


async def complete_pause(connection: AsyncConnection, engagement_id: UUID) -> None:
    await connection.execute(
        text("SELECT control.complete_pause(:engagement_id)"), {"engagement_id": engagement_id}
    )
