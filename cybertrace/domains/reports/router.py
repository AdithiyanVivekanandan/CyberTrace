from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import JSONResponse, Response

from cybertrace.api.dependencies import CurrentCaller, IdempotencyKey, PageQuery, answer
from cybertrace.core.paging import Page
from cybertrace.domains.reports import service
from cybertrace.domains.reports.schemas import JobAccepted, Report, Snapshot

router = APIRouter(prefix="/cases/{case_id}", tags=["reports"])
MEDIA = {
    "pdf": ("pdf", "application/pdf"),
    "csv": ("csv", "text/csv; charset=utf-8"),
    "xlsx": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "json": ("json", "application/json"),
    "evidence_zip": ("zip", "application/zip"),
}


@router.post("/snapshots", status_code=202, response_model=JobAccepted)
async def take_snapshot(caller: CurrentCaller, case_id: UUID, key: IdempotencyKey) -> JSONResponse:
    return answer(await service.request_job(caller, case_id, key, "profile", None))


@router.get("/snapshots")
async def list_snapshots(caller: CurrentCaller, case_id: UUID, page: PageQuery) -> Page[Snapshot]:
    return await service.list_snapshots(caller, case_id, page)


@router.get("/snapshots/{snapshot_id}")
async def get_snapshot(caller: CurrentCaller, case_id: UUID, snapshot_id: UUID) -> Snapshot:
    return await service.get_snapshot(caller, case_id, snapshot_id)


@router.post("/snapshots/{snapshot_id}/reports", status_code=202, response_model=JobAccepted)
async def write_report(
    caller: CurrentCaller, case_id: UUID, snapshot_id: UUID, key: IdempotencyKey
) -> JSONResponse:
    return answer(await service.request_job(caller, case_id, key, "report", snapshot_id))


@router.get("/reports")
async def list_reports(caller: CurrentCaller, case_id: UUID, page: PageQuery) -> Page[Report]:
    return await service.list_reports(caller, case_id, page)


@router.post("/reports/{report_id}/release", response_model=Report)
async def release_report(
    caller: CurrentCaller, case_id: UUID, report_id: UUID, key: IdempotencyKey
) -> JSONResponse:
    return answer(await service.release(caller, case_id, report_id, key))


@router.get("/exports/{export_id}")
async def download_export(caller: CurrentCaller, case_id: UUID, export_id: UUID) -> Response:
    export = await service.download(caller, case_id, export_id)
    suffix, media_type = MEDIA[export.format]
    headers = {
        "Content-Disposition": f'attachment; filename="report-{export.export_id}.{suffix}"',
        "X-Content-SHA256": export.sha256.hex(),
    }
    return Response(export.content, media_type=media_type, headers=headers)
