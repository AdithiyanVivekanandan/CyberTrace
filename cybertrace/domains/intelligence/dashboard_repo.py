"""The SQL behind the dashboard's findings, links and remarks."""

from uuid import UUID, uuid4

from cybertrace_contracts.names import Environment
from pydantic import BaseModel
from sqlalchemy import TextClause, text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.paging import Page, PageRequest
from cybertrace.db.idempotency import RequestKey
from cybertrace.db.queries import read_one, read_page
from cybertrace.domains.fields import Review
from cybertrace.domains.intelligence.normalize import NORMALIZER_VERSION, normalize
from cybertrace.domains.intelligence.schemas import (
    Assessment,
    Correction,
    Link,
    LinkReview,
    Match,
    NewRemark,
    Observation,
    ObservationFilter,
    ObservationReview,
    Remark,
    RemarkFilter,
    Span,
)

MAX_ITEMS = 100
OBSERVATIONS = text(
    "SELECT observation_id, review_state, obs_type, raw_value, normalized_value, claim_type,"
    " polarity, speaker_role, about_account_id AS account_id,"
    " CAST(:environment AS text) AS environment, origin, supersedes_id, source_deleted_at"
    " FROM intel.observations WHERE case_id = :case_id"
    " AND (CAST(:state AS text) IS NULL OR review_state = :state)"
    " ORDER BY created_at, observation_id LIMIT :limit OFFSET :offset"
)
SPANS = text(
    "SELECT s.event_id, coalesce(t.event_revision, 1) AS event_revision,"
    " encode(s.text_sha256, 'hex') AS text_sha256, s.source_kind, s.page, s.start_cp AS start,"
    ' s.end_cp AS "end", s.excerpt FROM intel.observation_sources s'
    " LEFT JOIN chat.turns t ON t.case_id = s.case_id AND t.event_id = s.event_id"
    " WHERE s.case_id = :case_id AND s.observation_id = :observation_id"
    " ORDER BY s.event_id, s.start_cp LIMIT :limit"
)
LINKS = text(
    "SELECT l.link_id, v.status, v.revision, l.account_a, l.account_b, l.relation_type,"
    " v.strength, v.explanation, ARRAY(SELECT s.observation_id FROM intel.link_support s"
    " WHERE s.link_id = v.link_id AND s.revision = v.revision ORDER BY 1) AS observation_ids"
    " FROM intel.links l JOIN intel.link_versions v"
    " ON v.link_id = l.link_id AND v.revision = l.current_revision"
    " WHERE l.case_id = :case_id ORDER BY l.link_id LIMIT :limit OFFSET :offset"
)
ASSESSMENTS = text(
    "SELECT a.assessment_id, a.review_state, a.account_id, a.category, a.rationale,"
    " ARRAY(SELECT s.observation_id FROM intel.assessment_support s"
    " WHERE s.assessment_id = a.assessment_id ORDER BY 1) AS observation_ids"
    " FROM intel.assessments a WHERE a.case_id = :case_id"
    " ORDER BY a.created_at, a.assessment_id LIMIT :limit OFFSET :offset"
)
REMARKS = text(
    "SELECT remark_id, target_kind, target_id, body, is_follow_up, at, author_id"
    " FROM intel.remarks WHERE case_id = :case_id"
    " AND (CAST(:target_id AS uuid) IS NULL OR target_id = :target_id)"
    " ORDER BY at, remark_id LIMIT :limit OFFSET :offset"
)
LOCK_SUPPORTED = text(
    "SELECT 1 FROM intel.link_versions v WHERE EXISTS (SELECT 1 FROM intel.link_support s"
    " WHERE s.link_id = v.link_id AND s.revision = v.revision AND s.case_id = :case_id"
    " AND s.observation_id = :observation_id AND s.role = 'supports') FOR UPDATE OF v"
)
WITHDRAW = text(
    "UPDATE intel.link_versions v SET status = 'SUPERSEDED' WHERE v.status = 'ACCEPTED'"
    " AND EXISTS (SELECT 1 FROM intel.link_support s"
    " WHERE s.link_id = v.link_id AND s.revision = v.revision AND s.case_id = :case_id"
    " AND s.observation_id = :observation_id AND s.role = 'supports')"
    " RETURNING v.link_id, v.revision"
)
# What a remark can be about. A remark on the case names the case itself.
TARGETS: dict[str, TextClause] = {
    "case": text("SELECT CAST(:target_id AS uuid) = :case_id"),
    "observation": text(
        "SELECT EXISTS (SELECT 1 FROM intel.observations"
        " WHERE case_id = :case_id AND observation_id = :target_id)"
    ),
    "link": text(
        "SELECT EXISTS (SELECT 1 FROM intel.links"
        " WHERE case_id = :case_id AND link_id = :target_id)"
    ),
    "assessment": text(
        "SELECT EXISTS (SELECT 1 FROM intel.assessments"
        " WHERE case_id = :case_id AND assessment_id = :target_id)"
    ),
    "profile": text(
        "SELECT EXISTS (SELECT 1 FROM intel.account_profile_versions"
        " WHERE case_id = :case_id AND account_id = :target_id)"
    ),
}


async def list_observations(
    connection: AsyncConnection, case_id: UUID, wanted: ObservationFilter, environment: Environment
) -> Page[Observation]:
    values = {"case_id": case_id, "state": wanted.review_state, "environment": environment}
    return await read_page(connection, OBSERVATIONS, values, wanted, Observation)


async def has_target(
    connection: AsyncConnection, case_id: UUID, kind: str, target_id: UUID
) -> bool:
    result = await connection.execute(TARGETS[kind], {"case_id": case_id, "target_id": target_id})
    return bool(result.scalar_one())


async def spans(connection: AsyncConnection, case_id: UUID, observation_id: UUID) -> list[Span]:
    values = {"case_id": case_id, "observation_id": observation_id, "limit": MAX_ITEMS}
    result = await connection.execute(SPANS, values)
    return [Span.model_validate(dict(row)) for row in result.mappings()]


async def matches(connection: AsyncConnection, observation_id: UUID) -> list[Match]:
    """The database decides which other cases this user may learn about."""
    result = await connection.execute(
        text("SELECT * FROM intel.cross_case_matches(:id) ORDER BY 6, 2, 3 LIMIT :limit"),
        {"id": observation_id, "limit": MAX_ITEMS},
    )
    return [Match.model_validate(dict(row)) for row in result.mappings()]


async def list_links(connection: AsyncConnection, case_id: UUID, page: PageRequest) -> Page[Link]:
    return await read_page(connection, LINKS, {"case_id": case_id}, page, Link)


async def list_assessments(
    connection: AsyncConnection, case_id: UUID, page: PageRequest
) -> Page[Assessment]:
    return await read_page(connection, ASSESSMENTS, {"case_id": case_id}, page, Assessment)


class ProfileRow(BaseModel):
    account_id: UUID
    version: int
    review_state: str
    stale: bool
    assertions: str


async def latest_profile(
    connection: AsyncConnection, case_id: UUID, account_id: UUID
) -> ProfileRow | None:
    query = text(
        "SELECT account_id, version, review_state, stale,"
        " CAST(coalesce(content->'assertions', '[]') AS text) AS assertions"
        " FROM intel.account_profile_versions"
        " WHERE case_id = :case_id AND account_id = :account_id ORDER BY version DESC LIMIT 1"
    )
    values = {"case_id": case_id, "account_id": account_id}
    return await read_one(connection, query, values, ProfileRow)


class Reviewed(BaseModel):
    """What a review is about to change. The row is locked until the transaction ends."""

    state: str
    current: bool


async def lock_observation(
    connection: AsyncConnection, case_id: UUID, observation_id: UUID
) -> Reviewed | None:
    query = text(
        "SELECT review_state AS state, true AS current FROM intel.observations"
        " WHERE case_id = :case_id AND observation_id = :observation_id FOR UPDATE"
    )
    values = {"case_id": case_id, "observation_id": observation_id}
    return await read_one(connection, query, values, Reviewed)


async def lock_link(
    connection: AsyncConnection, case_id: UUID, link_id: UUID, revision: int
) -> Reviewed | None:
    query = text(
        "SELECT v.status AS state, v.revision = l.current_revision AS current"
        " FROM intel.link_versions v JOIN intel.links l ON l.link_id = v.link_id"
        " WHERE v.case_id = :case_id AND v.link_id = :link_id AND v.revision = :revision"
        " FOR UPDATE OF v"
    )
    values = {"case_id": case_id, "link_id": link_id, "revision": revision}
    return await read_one(connection, query, values, Reviewed)


class LinkVersion(BaseModel):
    link_id: UUID
    revision: int


async def withdraw_links(
    connection: AsyncConnection, case_id: UUID, observation_id: UUID
) -> list[LinkVersion]:
    """An accepted link that rests on this finding loses its standing. Its versions are all locked
    first, so that one which is being accepted at this moment is seen too.
    """
    values = {"case_id": case_id, "observation_id": observation_id}
    await connection.execute(LOCK_SUPPORTED, values)
    result = await connection.execute(WITHDRAW, values)
    return [LinkVersion.model_validate(dict(row)) for row in result.mappings()]


async def correct_observation(
    connection: AsyncConnection, case_id: UUID, observation_id: UUID, wanted: Correction
) -> UUID:
    """A new finding with the same sources. The investigator stated it, so it is accepted."""
    corrected_id = uuid4()
    result = await connection.execute(
        text("SELECT obs_type FROM intel.observations WHERE observation_id = :id"),
        {"id": observation_id},
    )
    obs_type = wanted.obs_type or result.scalar_one()
    normalized, valid = normalize(obs_type, wanted.raw_value)
    values = {
        "new_id": corrected_id,
        "old_id": observation_id,
        "case_id": case_id,
        "obs_type": obs_type,
        "raw_value": wanted.raw_value,
        "normalized": normalized,
        "normalizer": NORMALIZER_VERSION,
        "valid": valid,
        "claim_type": wanted.claim_type,
        "polarity": wanted.polarity,
        "speaker_role": wanted.speaker_role,
    }
    for statement in (
        "INSERT INTO intel.observations (observation_id, case_id, lead_id, origin, obs_type,"
        " raw_value, normalized_value, normalizer_version, format_valid, claim_type, polarity,"
        " speaker_role, about_account_id, review_state, supersedes_id, source_deleted_at)"
        " SELECT :new_id, case_id, lead_id, 'investigator', :obs_type, :raw_value, :normalized,"
        " :normalizer, :valid, coalesce(:claim_type, claim_type), coalesce(:polarity, polarity),"
        " coalesce(:speaker_role, speaker_role), about_account_id, 'ACCEPTED', observation_id,"
        " source_deleted_at FROM intel.observations"
        " WHERE case_id = :case_id AND observation_id = :old_id",
        "INSERT INTO intel.observation_sources (case_id, observation_id, event_id, text_sha256,"
        " field, start_cp, end_cp, excerpt, source_kind, page)"
        " SELECT case_id, :new_id, event_id, text_sha256, field, start_cp, end_cp, excerpt,"
        " source_kind, page FROM intel.observation_sources"
        " WHERE case_id = :case_id AND observation_id = :old_id",
    ):
        await connection.execute(text(statement), values)
    return corrected_id


def review_values(
    case_id: UUID, reviewer_id: UUID, decision: str, rationale: str | None, key: RequestKey
) -> dict[str, object]:
    return {
        "review_id": uuid4(),
        "case_id": case_id,
        "reviewer_id": reviewer_id,
        "decision": decision,
        "rationale": rationale,
        "key": f"{reviewer_id}:{key.key}",
        "request_sha256": key.request_sha256,
    }


async def record_observation_review(
    connection: AsyncConnection,
    values: dict[str, object],
    observation_id: UUID,
    review: ObservationReview,
    state: str,
    corrected_id: UUID | None,
) -> Review:
    """The review and the new state, in the caller's transaction."""
    values |= {"observation_id": observation_id, "corrected_id": corrected_id, "state": state}
    result = await connection.execute(
        text(
            "INSERT INTO intel.observation_reviews (review_id, case_id, observation_id,"
            " reviewer_id, decision, corrected_observation_id, rationale, idempotency_key,"
            " request_sha256) VALUES (:review_id, :case_id, :observation_id, :reviewer_id,"
            " :decision, :corrected_id, :rationale, :key, :request_sha256) RETURNING at"
        ),
        values,
    )
    at = result.scalar_one()
    await connection.execute(
        text(
            "UPDATE intel.observations SET review_state = :state"
            " WHERE observation_id = :observation_id"
        ),
        values,
    )
    return Review.model_validate(
        {"review_id": values["review_id"], "decision": review.decision, "at": at}
    )


async def record_link_review(
    connection: AsyncConnection,
    values: dict[str, object],
    link_id: UUID,
    review: LinkReview,
    status: str,
) -> Review:
    """The database refuses to accept a link whose support does not hold (CT422)."""
    values |= {"link_id": link_id, "revision": review.revision, "status": status}
    result = await connection.execute(
        text(
            "INSERT INTO intel.link_reviews (review_id, case_id, link_id, revision, reviewer_id,"
            " decision, rationale, idempotency_key, request_sha256) VALUES (:review_id, :case_id,"
            " :link_id, :revision, :reviewer_id, :decision, :rationale, :key, :request_sha256)"
            " RETURNING at"
        ),
        values,
    )
    at = result.scalar_one()
    await connection.execute(
        text(
            "UPDATE intel.link_versions SET status = :status"
            " WHERE link_id = :link_id AND revision = :revision"
        ),
        values,
    )
    return Review.model_validate(
        {"review_id": values["review_id"], "decision": review.decision, "at": at}
    )


async def insert_remark(
    connection: AsyncConnection, case_id: UUID, author_id: UUID, new: NewRemark
) -> Remark:
    query = text(
        "INSERT INTO intel.remarks (remark_id, case_id, target_kind, target_id, author_id, body,"
        " is_follow_up) VALUES (:remark_id, :case_id, :target_kind, :target_id, :author_id,"
        " :body, :is_follow_up)"
        " RETURNING remark_id, target_kind, target_id, body, is_follow_up, at, author_id"
    )
    values = new.model_dump() | {"remark_id": uuid4(), "case_id": case_id, "author_id": author_id}
    result = await connection.execute(query, values)
    return Remark.model_validate(dict(result.mappings().one()))


async def list_remarks(
    connection: AsyncConnection, case_id: UUID, wanted: RemarkFilter
) -> Page[Remark]:
    values = {"case_id": case_id, "target_id": wanted.target_id}
    return await read_page(connection, REMARKS, values, wanted, Remark)
