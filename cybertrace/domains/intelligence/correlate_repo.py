"""The SQL of correlation: which findings may be compared, and the links built on them."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID, uuid4

from cybertrace_contracts.agents import Observation
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

# What an account itself stated. Negated, hypothetical, quoted and rejected values are left out.
ELIGIBLE = (
    "SELECT observation_id, about_account_id AS account_id, obs_type,"
    " normalized_value AS value FROM intel.observations"
    " WHERE case_id = :case_id AND about_account_id IS NOT NULL AND normalized_value IS NOT NULL"
    " AND polarity = 'affirmed' AND speaker_role = 'participant' AND claim_type <> 'inferred'"
    " AND review_state NOT IN ('REJECTED','SUPERSEDED')"
)


@dataclass(frozen=True)
class Finding:
    observation_id: UUID
    account_id: UUID
    obs_type: str
    value: str


@dataclass(frozen=True)
class Candidate:
    """A link the findings support now. The first five fields name the link."""

    account_a: UUID
    account_b: UUID
    relation_type: str
    basis_type: str
    basis_value: str
    strength: str
    explanation: str
    supports: frozenset[UUID]

    @property
    def key(self) -> tuple[UUID, UUID, str, str, str]:
        return (
            self.account_a,
            self.account_b,
            self.relation_type,
            self.basis_type,
            self.basis_value,
        )


@dataclass(frozen=True)
class Stored:
    link_id: UUID
    account_a: UUID
    account_b: UUID
    relation_type: str
    basis_type: str
    basis_value: str
    revision: int
    strength: str
    status: str
    supports: list[UUID]

    @property
    def key(self) -> tuple[UUID, UUID, str, str, str]:
        return (
            self.account_a,
            self.account_b,
            self.relation_type,
            self.basis_type,
            self.basis_value,
        )


async def eligible(connection: AsyncConnection, case_id: UUID) -> list[Finding]:
    result = await connection.execute(
        text(ELIGIBLE + " ORDER BY created_at, observation_id"), {"case_id": case_id}
    )
    return [Finding(**row) for row in result.mappings()]


async def alike(
    connection: AsyncConnection,
    case_id: UUID,
    types: Sequence[str],
    threshold: float,
    limit: int,
) -> list[tuple[str, str, str]]:
    """Pairs of different values of one type that look alike: (type, value, value)."""
    result = await connection.execute(
        text(
            f"WITH found AS ({ELIGIBLE}), seen AS (SELECT DISTINCT obs_type, value FROM found"  # noqa: S608 - a constant
            " WHERE obs_type = ANY (CAST(:types AS text[])))"
            " SELECT a.obs_type, a.value, b.value FROM seen a JOIN seen b"
            " ON a.obs_type = b.obs_type AND a.value < b.value"
            " AND public.similarity(a.value, b.value) >= CAST(:threshold AS real)"
            " ORDER BY 1, 2, 3 LIMIT :limit"
        ),
        {"case_id": case_id, "types": list(types), "threshold": threshold, "limit": limit},
    )
    return [(row[0], row[1], row[2]) for row in result]


async def observations(connection: AsyncConnection, case_id: UUID) -> list[Observation]:
    """What Member 4's agent reads: the newest findings that still stand."""
    result = await connection.execute(
        text(
            "SELECT observation_id, about_account_id AS account_id, obs_type, raw_value,"
            " normalized_value, claim_type, polarity, speaker_role FROM intel.observations"
            " WHERE case_id = :case_id AND review_state NOT IN ('REJECTED','SUPERSEDED')"
            " ORDER BY created_at DESC, observation_id LIMIT 2000"
        ),
        {"case_id": case_id},
    )
    return [Observation.model_validate(dict(row)) for row in result.mappings()]


async def stored(connection: AsyncConnection, case_id: UUID) -> list[Stored]:
    """Every link of the case with its current version."""
    result = await connection.execute(
        text(
            "SELECT l.link_id, l.account_a, l.account_b, l.relation_type, l.basis_type,"
            " l.basis_value, v.revision, v.strength, v.status,"
            " ARRAY(SELECT s.observation_id FROM intel.link_support s"
            " WHERE s.link_id = v.link_id AND s.revision = v.revision AND s.role = 'supports')"
            " AS supports FROM intel.links l JOIN intel.link_versions v"
            " ON v.link_id = l.link_id AND v.revision = l.current_revision"
            " WHERE l.case_id = :case_id"
        ),
        {"case_id": case_id},
    )
    return [Stored(**row) for row in result.mappings()]


async def insert_link(connection: AsyncConnection, case_id: UUID, wanted: Candidate) -> UUID:
    link_id = uuid4()
    await connection.execute(
        text(
            "INSERT INTO intel.links (link_id, case_id, account_a, account_b, relation_type,"
            " basis_type, basis_value) VALUES (:link_id, :case_id, :a, :b, :relation, :basis,"
            " :value)"
        ),
        {
            "link_id": link_id,
            "case_id": case_id,
            "a": wanted.account_a,
            "b": wanted.account_b,
            "relation": wanted.relation_type,
            "basis": wanted.basis_type,
            "value": wanted.basis_value,
        },
    )
    return link_id


async def insert_version(
    connection: AsyncConnection,
    case_id: UUID,
    link_id: UUID,
    revision: int,
    wanted: Candidate,
    rule_version: str,
) -> None:
    """A new current version of a link, with the findings it rests on."""
    values = {"case_id": case_id, "link_id": link_id, "revision": revision}
    await connection.execute(
        text(
            "INSERT INTO intel.link_versions (case_id, link_id, revision, rule_version, strength,"
            " explanation) VALUES (:case_id, :link_id, :revision, :rule, :strength, :explanation)"
        ),
        values
        | {
            "rule": rule_version,
            "strength": wanted.strength,
            "explanation": wanted.explanation,
        },
    )
    await connection.execute(
        text(
            "INSERT INTO intel.link_support (case_id, link_id, revision, observation_id, role)"
            " SELECT :case_id, :link_id, :revision, CAST(item AS uuid), 'supports'"
            " FROM json_array_elements_text(CAST(:supports AS json)) AS item"
        ),
        values | {"supports": json.dumps([str(found) for found in sorted(wanted.supports)])},
    )
    await connection.execute(
        text("UPDATE intel.links SET current_revision = :revision WHERE link_id = :link_id"),
        values,
    )


async def supersede(connection: AsyncConnection, link_id: UUID, revision: int) -> None:
    await connection.execute(
        text(
            "UPDATE intel.link_versions SET status = 'SUPERSEDED'"
            " WHERE link_id = :link_id AND revision = :revision"
        ),
        {"link_id": link_id, "revision": revision},
    )
