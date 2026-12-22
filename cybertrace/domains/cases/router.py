from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from cybertrace.api.dependencies import CurrentCaller, IdempotencyKey, PageQuery, answer
from cybertrace.core.paging import Page
from cybertrace.domains.cases import service
from cybertrace.domains.cases.schemas import (
    Case,
    ConsentRevocation,
    Lead,
    Member,
    NewCase,
    NewLead,
    NewMember,
    NewParticipant,
    Participant,
    RevokedConsent,
)

router = APIRouter(prefix="/cases", tags=["cases"])


@router.get("")
async def list_cases(caller: CurrentCaller, page: PageQuery) -> Page[Case]:
    return await service.list_cases(caller, page)


@router.post("", status_code=201, response_model=Case)
async def create_case(caller: CurrentCaller, key: IdempotencyKey, new: NewCase) -> JSONResponse:
    return answer(await service.create_case(caller, key, new))


@router.get("/{case_id}")
async def get_case(caller: CurrentCaller, case_id: UUID) -> Case:
    return await service.get_case(caller, case_id)


@router.post("/{case_id}/members", status_code=201, response_model=Member)
async def add_member(
    caller: CurrentCaller, case_id: UUID, key: IdempotencyKey, new: NewMember
) -> JSONResponse:
    return answer(await service.add_member(caller, case_id, key, new))


@router.get("/{case_id}/leads")
async def list_leads(caller: CurrentCaller, case_id: UUID, page: PageQuery) -> Page[Lead]:
    return await service.list_leads(caller, case_id, page)


@router.post("/{case_id}/leads", status_code=201, response_model=Lead)
async def create_lead(
    caller: CurrentCaller, case_id: UUID, key: IdempotencyKey, new: NewLead
) -> JSONResponse:
    return answer(await service.create_lead(caller, case_id, key, new))


@router.get("/{case_id}/participants")
async def list_participants(
    caller: CurrentCaller, case_id: UUID, page: PageQuery
) -> Page[Participant]:
    return await service.list_participants(caller, case_id, page)


@router.post("/{case_id}/participants", status_code=201, response_model=Participant)
async def create_participant(
    caller: CurrentCaller, case_id: UUID, key: IdempotencyKey, new: NewParticipant
) -> JSONResponse:
    return answer(await service.create_participant(caller, case_id, key, new))


@router.post(
    "/{case_id}/participants/{participant_id}/consent-revocations", response_model=RevokedConsent
)
async def revoke_consent(
    caller: CurrentCaller,
    case_id: UUID,
    participant_id: UUID,
    key: IdempotencyKey,
    new: ConsentRevocation,
) -> JSONResponse:
    return answer(await service.revoke_consent(caller, case_id, participant_id, key, new))
