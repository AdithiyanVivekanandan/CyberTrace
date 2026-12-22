from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.errors import AppError
from cybertrace.core.paging import Page, PageRequest
from cybertrace.db import audit
from cybertrace.db.idempotency import Reply, RequestKey, run_once
from cybertrace.domains.auth.service import Caller
from cybertrace.domains.cases import repo
from cybertrace.domains.cases.schemas import (
    Case,
    ConsentRevocation,
    Lead,
    NewCase,
    NewLead,
    NewMember,
    NewParticipant,
    Participant,
    RevokedConsent,
)


def found[Item](item: Item | None) -> Item:
    if item is None:
        raise AppError("NOT_FOUND", "Not found.")
    return item


async def readable_case(connection: AsyncConnection, case_id: UUID) -> Case:
    """The case, or 404 if it does not exist for this caller."""
    return found(await repo.find_case(connection, case_id))


async def writable_case(connection: AsyncConnection, case_id: UUID) -> Case:
    """The case if this caller may change it. Checked before a stored reply is repeated, too.

    A case that does not exist and one of somebody else get the same answer.
    """
    case = await repo.find_case(connection, case_id)
    if case is None:
        raise AppError("NOT_A_MEMBER", "You are not a member of this case.")
    if case.my_role == "viewer":
        raise AppError("FORBIDDEN", "Viewers cannot change a case.")
    return case


async def list_cases(caller: Caller, page: PageRequest) -> Page[Case]:
    async with caller.transaction() as connection:
        return await repo.list_cases(connection, page)


async def get_case(caller: Caller, case_id: UUID) -> Case:
    async with caller.case_transaction(case_id) as connection:
        return await readable_case(connection, case_id)


async def create_case(caller: Caller, key: RequestKey, new: NewCase) -> Reply:
    async with caller.transaction() as connection:

        async def work() -> Reply:
            case_id = uuid4()
            await repo.create_case(connection, case_id, new)
            return Reply.of(201, await readable_case(connection, case_id))

        return await run_once(connection, caller.me.user_id, "case.create", key, work)


async def add_member(caller: Caller, case_id: UUID, key: RequestKey, new: NewMember) -> Reply:
    async with caller.case_transaction(case_id) as connection:
        case = await writable_case(connection, case_id)
        if case.my_role != "lead":
            raise AppError("FORBIDDEN", "Only the case lead can change members.")

        async def work() -> Reply:
            await repo.lock_members(connection, case_id)
            user_id = await repo.find_user_id(connection, new.email)
            if user_id is None:
                raise AppError("NOT_FOUND", "There is no user with this email.")
            if user_id == caller.me.user_id and new.role != "lead":
                raise AppError("INVALID_TRANSITION", "Another lead must change your role.")
            await repo.grant_membership(connection, case_id, user_id, new.role)
            return Reply.of(201, found(await repo.find_member(connection, case_id, user_id)))

        return await run_once(connection, caller.me.user_id, "member.add", key, work)


async def list_leads(caller: Caller, case_id: UUID, page: PageRequest) -> Page[Lead]:
    async with caller.case_transaction(case_id) as connection:
        await readable_case(connection, case_id)
        return await repo.list_leads(connection, case_id, page)


async def create_lead(caller: Caller, case_id: UUID, key: RequestKey, new: NewLead) -> Reply:
    async with caller.case_transaction(case_id) as connection:
        await writable_case(connection, case_id)

        async def work() -> Reply:
            lead_id = await repo.create_lead(connection, case_id, caller.me.user_id, new)
            await audit.log(connection, case_id, "lead.create", "lead", lead_id)
            return Reply.of(201, found(await repo.find_lead(connection, case_id, lead_id)))

        return await run_once(connection, caller.me.user_id, "lead.create", key, work)


async def list_participants(caller: Caller, case_id: UUID, page: PageRequest) -> Page[Participant]:
    async with caller.case_transaction(case_id) as connection:
        await readable_case(connection, case_id)
        return await repo.list_participants(connection, case_id, page)


async def create_participant(
    caller: Caller, case_id: UUID, key: RequestKey, new: NewParticipant
) -> Reply:
    async with caller.case_transaction(case_id) as connection:
        await writable_case(connection, case_id)

        async def work() -> Reply:
            created = await repo.create_participant(connection, case_id, new)
            await audit.log(connection, case_id, "participant.create", "participant", created)
            return Reply.of(201, found(await repo.find_participant(connection, case_id, created)))

        return await run_once(connection, caller.me.user_id, "participant.create", key, work)


async def get_participant(
    connection: AsyncConnection, case_id: UUID, participant_id: UUID
) -> Participant:
    return found(await repo.find_participant(connection, case_id, participant_id))


async def revoke_consent(
    caller: Caller, case_id: UUID, participant_id: UUID, key: RequestKey, new: ConsentRevocation
) -> Reply:
    async with caller.case_transaction(case_id) as connection:
        await writable_case(connection, case_id)

        async def work() -> Reply:
            await get_participant(connection, case_id, participant_id)
            ended = await repo.revoke_consent(connection, case_id, participant_id, new.reason)
            for engagement in ended:  # The database function writes the journal, not the live feed.
                state = engagement.model_dump(mode="json")
                await audit.emit(connection, case_id, "engagement.changed", state)
            result = RevokedConsent(participant_id=participant_id, ended_engagements=ended)
            return Reply.of(200, result)

        return await run_once(connection, caller.me.user_id, "consent.revoke", key, work)
