from uuid import UUID

from fastapi import APIRouter, Response

from cybertrace.api.dependencies import CurrentCaller, EvidenceEngine
from cybertrace.domains.evidence import service
from cybertrace.domains.evidence.schemas import Event

router = APIRouter(prefix="/cases/{case_id}", tags=["evidence"])


@router.get("/events/{event_id}")
async def get_event(
    caller: CurrentCaller, evidence: EvidenceEngine, case_id: UUID, event_id: UUID
) -> Event:
    return await service.get_event(caller, evidence, case_id, event_id)


@router.get("/receipts/{receipt_id}/raw", response_class=Response)
async def get_receipt(
    caller: CurrentCaller, evidence: EvidenceEngine, case_id: UUID, receipt_id: UUID
) -> Response:
    """The bytes exactly as received, always as a download so that a browser never renders them."""
    raw = await service.get_receipt(caller, evidence, case_id, receipt_id)
    disposition = f'attachment; filename="receipt-{receipt_id}.bin"'
    return Response(
        raw, media_type="application/octet-stream", headers={"Content-Disposition": disposition}
    )
