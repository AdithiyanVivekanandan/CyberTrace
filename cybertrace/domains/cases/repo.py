from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.paging import Page, PageRequest
from cybertrace.db.queries import read_one, read_page
from cybertrace.domains.cases.schemas import (
    Case,
    CaseRole,
    EndedEngagement,
    Lead,
    Member,
    NewCase,
    NewLead,
    NewParticipant,
    Participant,
)

LIST_CASES = text(
    "SELECT case_id, case_ref, title, category, workspace, status, background, created_at,"
    " control.member_role(case_id) AS my_role FROM control.cases"
    " ORDER BY created_at DESC, case_id LIMIT :limit OFFSET :offset"
)
FIND_CASE = text(
    "SELECT case_id, case_ref, title, category, workspace, status, background, created_at,"
    " control.member_role(case_id) AS my_role FROM control.cases WHERE case_id = :case_id"
)
FIND_MEMBER = text(
    "SELECT m.user_id, u.email, u.display_name, m.role FROM control.case_members m"
    " JOIN control.users u ON u.user_id = m.user_id"
    " WHERE m.case_id = :case_id AND m.user_id = :user_id AND m.revoked_at IS NULL"
)
LIST_LEADS = text(
    "SELECT lead_id, kind, value, platform, origin, source_ref, notes, created_by, created_at"
    " FROM control.case_leads WHERE case_id = :case_id"
    " ORDER BY created_at, lead_id LIMIT :limit OFFSET :offset"
)
FIND_LEAD = text(
    "SELECT lead_id, kind, value, platform, origin, source_ref, notes, created_by, created_at"
    " FROM control.case_leads WHERE case_id = :case_id AND lead_id = :lead_id"
)
LIST_PARTICIPANTS = text(
    "SELECT participant_id, label, consent_ref, consent_at, revoked_at"
    " FROM control.test_participants WHERE case_id = :case_id"
    " ORDER BY consent_at, participant_id LIMIT :limit OFFSET :offset"
)
FIND_PARTICIPANT = text(
    "SELECT participant_id, label, consent_ref, consent_at, revoked_at"
    " FROM control.test_participants WHERE case_id = :case_id AND participant_id = :participant_id"
)


async def list_cases(connection: AsyncConnection, page: PageRequest) -> Page[Case]:
    return await read_page(connection, LIST_CASES, {}, page, Case)


async def find_case(connection: AsyncConnection, case_id: UUID) -> Case | None:
    return await read_one(connection, FIND_CASE, {"case_id": case_id}, Case)


async def create_case(connection: AsyncConnection, case_id: UUID, case: NewCase) -> None:
    await connection.execute(
        text(
            "SELECT control.create_case(:case_id, :case_ref, :title, :category, :workspace,"
            " :background)"
        ),
        {"case_id": case_id, **case.model_dump()},
    )


async def lock_members(connection: AsyncConnection, case_id: UUID) -> None:
    """Make membership changes of one case take turns until the transaction ends."""
    await connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('members:' || :case_id, 0))"),
        {"case_id": str(case_id)},
    )


async def find_user_id(connection: AsyncConnection, email: str) -> UUID | None:
    result = await connection.execute(
        text("SELECT user_id FROM control.users WHERE email = lower(:email)"), {"email": email}
    )
    return result.scalar_one_or_none()


async def grant_membership(
    connection: AsyncConnection, case_id: UUID, user_id: UUID, role: CaseRole
) -> None:
    await connection.execute(
        text("SELECT control.grant_membership(:case_id, :user_id, :role)"),
        {"case_id": case_id, "user_id": user_id, "role": role},
    )


async def find_member(connection: AsyncConnection, case_id: UUID, user_id: UUID) -> Member | None:
    values = {"case_id": case_id, "user_id": user_id}
    return await read_one(connection, FIND_MEMBER, values, Member)


async def list_leads(connection: AsyncConnection, case_id: UUID, page: PageRequest) -> Page[Lead]:
    return await read_page(connection, LIST_LEADS, {"case_id": case_id}, page, Lead)


async def find_lead(connection: AsyncConnection, case_id: UUID, lead_id: UUID) -> Lead | None:
    return await read_one(connection, FIND_LEAD, {"case_id": case_id, "lead_id": lead_id}, Lead)


async def create_lead(
    connection: AsyncConnection, case_id: UUID, user_id: UUID, lead: NewLead
) -> UUID:
    lead_id = uuid4()
    await connection.execute(
        text(
            "INSERT INTO control.case_leads"
            " (lead_id, case_id, kind, platform, value, origin, source_ref, notes, created_by)"
            " VALUES (:lead_id, :case_id, :kind, :platform, :value, :origin, :source_ref, :notes,"
            " :user_id)"
        ),
        {"lead_id": lead_id, "case_id": case_id, "user_id": user_id, **lead.model_dump()},
    )
    return lead_id


async def list_participants(
    connection: AsyncConnection, case_id: UUID, page: PageRequest
) -> Page[Participant]:
    return await read_page(connection, LIST_PARTICIPANTS, {"case_id": case_id}, page, Participant)


async def find_participant(
    connection: AsyncConnection, case_id: UUID, participant_id: UUID
) -> Participant | None:
    values = {"case_id": case_id, "participant_id": participant_id}
    return await read_one(connection, FIND_PARTICIPANT, values, Participant)


async def create_participant(
    connection: AsyncConnection, case_id: UUID, participant: NewParticipant
) -> UUID:
    participant_id = uuid4()
    await connection.execute(
        text(
            "INSERT INTO control.test_participants"
            " (participant_id, case_id, label, consent_ref, consent_at)"
            " VALUES (:participant_id, :case_id, :label, :consent_ref, :consent_at)"
        ),
        {"participant_id": participant_id, "case_id": case_id, **participant.model_dump()},
    )
    return participant_id


async def revoke_consent(
    connection: AsyncConnection, case_id: UUID, participant_id: UUID, reason: str
) -> list[EndedEngagement]:
    """Withdraw consent, and return the engagements that this ended."""
    values = {"case_id": case_id, "participant_id": participant_id}
    still_open = await connection.execute(
        text(
            "SELECT engagement_id FROM control.engagements WHERE case_id = :case_id"
            " AND participant_id = :participant_id AND mode NOT IN ('TERMINATED', 'EXPIRED')"
            " ORDER BY engagement_id"
        ),
        values,
    )
    engagement_ids = list(still_open.scalars())
    for engagement_id in engagement_ids:  # The function reads the epoch before it takes the lock.
        await connection.execute(
            text("SELECT control.engagement_lock(:engagement_id)"), {"engagement_id": engagement_id}
        )
    await connection.execute(
        text("SELECT control.revoke_consent(:participant_id, :reason)"), values | {"reason": reason}
    )
    ended = await connection.execute(
        text(
            "SELECT engagement_id, mode, epoch FROM control.engagements"
            " WHERE case_id = :case_id AND engagement_id = ANY(:ids) AND mode = 'TERMINATED'"
        ),
        {"case_id": case_id, "ids": engagement_ids},
    )
    return [EndedEngagement.model_validate(dict(row)) for row in ended.mappings()]
