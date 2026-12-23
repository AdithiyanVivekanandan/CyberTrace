from uuid import UUID

from fastapi import APIRouter, Request

from cybertrace.api.dependencies import CurrentCaller, Intake
from cybertrace.domains.uploads import service
from cybertrace.domains.uploads.schemas import Document

router = APIRouter(prefix="/cases/{case_id}/uploads", tags=["uploads"])
FILE_BODY = {
    "requestBody": {
        "required": True,
        "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
    }
}


@router.post("", status_code=202, openapi_extra=FILE_BODY)
async def upload_document(
    caller: CurrentCaller, intake: Intake, case_id: UUID, request: Request
) -> Document:
    """The body is the file itself. No file name is sent or kept."""
    return await service.upload(caller, intake, case_id, request.stream())
