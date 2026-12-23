"""What a report may say: the whole case, read at one moment and kept as it was.

One statement reads it, so everything in it is true at the same time. Message texts live in
evidence_db and are added by event ID, which never changes.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

# The stored JSON. Any: its shape is what the queries below select, and it is read as JSON.
Document = dict[str, Any]
# Each part is a list of rows of one case. Row-level security keeps every table to that case.
PARTS = {
    "platforms": (
        "SELECT DISTINCT c.connection_id, c.provider, c.label, c.account_ref, c.environment,"
        " c.auth_state, c.verified_live_at FROM control.engagements e"
        " JOIN channel.connections c ON c.connection_id = e.connection_id"
        " WHERE e.case_id = :case_id"
    ),
    "engagements": (
        "SELECT engagement_id, connection_id, objective, mode, allowed_actions, approved_by,"
        " approved_at, expires_at FROM control.engagements WHERE case_id = :case_id"
        " ORDER BY engagement_id"
    ),
    "accounts": (
        "SELECT account_id, provider, provider_account_ref, display_label, kind"
        " FROM chat.accounts WHERE case_id = :case_id ORDER BY account_id"
    ),
    "messages": (
        "SELECT i.event_id, i.thread_id, i.kind, i.origin, i.accepted_at AS at,"
        " t.author_account_id, encode(i.text_sha256, 'hex') AS sha256,"
        " x.extraction_id, coalesce(r.extraction, 'none') AS routed"
        " FROM work.inbox i"
        " LEFT JOIN chat.turns t ON t.case_id = i.case_id AND t.event_id = i.event_id"
        " LEFT JOIN work.event_routing r ON r.kind = i.kind AND r.origin = i.origin"
        " LEFT JOIN LATERAL (SELECT extraction_id FROM intel.extractions x"
        " WHERE x.case_id = i.case_id AND x.event_id = i.event_id"
        " ORDER BY created_at DESC LIMIT 1) x ON true"
        " WHERE i.case_id = :case_id ORDER BY i.capture_seq"
    ),
    "proposals": (
        "SELECT proposal_id, thread_id, action, status, draft_text,"
        " policy_result->'reasons' AS reasons, created_at FROM chat.proposals"
        " WHERE case_id = :case_id ORDER BY created_at"
    ),
    "sends": (
        "SELECT dispatch_id, thread_id, kind, origin, status, content_text, reconcile_note,"
        " created_at FROM chat.dispatches WHERE case_id = :case_id ORDER BY created_at"
    ),
    "observations": (
        "SELECT o.observation_id, o.about_account_id AS account_id, o.obs_type, o.raw_value,"
        " o.normalized_value, o.claim_type, o.polarity, o.speaker_role, o.origin,"
        " o.review_state, ARRAY(SELECT DISTINCT s.event_id FROM intel.observation_sources s"
        " WHERE s.observation_id = o.observation_id) AS event_ids"
        " FROM intel.observations o WHERE o.case_id = :case_id"
        " ORDER BY o.created_at, o.observation_id"
    ),
    "links": (
        "SELECT l.link_id, v.revision, l.account_a, l.account_b, l.relation_type,"
        " l.basis_value, v.strength, v.status, v.explanation,"
        " ARRAY(SELECT s.observation_id FROM intel.link_support s"
        " WHERE s.link_id = v.link_id AND s.revision = v.revision) AS observation_ids"
        " FROM intel.links l JOIN intel.link_versions v"
        " ON v.link_id = l.link_id AND v.revision = l.current_revision"
        " WHERE l.case_id = :case_id AND v.status <> 'SUPERSEDED' ORDER BY l.link_id"
    ),
    "patterns": (
        "SELECT run_id, model_name, finished_at, validated_output AS output FROM work.agent_runs"
        " WHERE case_id = :case_id AND agent = 'communication_analysis' AND outcome = 'ok'"
        " ORDER BY started_at"
    ),
    "remarks": (
        "SELECT target_kind, target_id, body, is_follow_up, at FROM intel.remarks"
        " WHERE case_id = :case_id ORDER BY at"
    ),
    "sources": (
        "SELECT source_id, url, approved_at, revoked_at FROM control.approved_sources"
        " WHERE case_id = :case_id ORDER BY url"
    ),
    "commands": (
        "SELECT engagement_id, command, actor_user_id, reason, at FROM control.engagement_commands"
        " WHERE case_id = :case_id ORDER BY at"
    ),
}


def statement() -> str:
    parts = [
        f"'{name}', (SELECT coalesce(jsonb_agg(to_jsonb(q)), '[]') FROM ({query}) q)"  # noqa: S608 - constants
        for name, query in PARTS.items()
    ]
    case = (
        "'case', (SELECT to_jsonb(c) FROM (SELECT case_id, case_ref, title, workspace, created_at"
        " FROM control.cases WHERE case_id = :case_id) c), 'frozen_at', now()"
    )
    return f"SELECT jsonb_build_object({case}, {', '.join(parts)})"


async def read(connection: AsyncConnection, case_id: UUID) -> Document:
    result = await connection.execute(text(statement()), {"case_id": case_id})
    document: Document = result.scalar_one()
    return document
