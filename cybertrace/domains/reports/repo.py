"""The SQL of snapshots, report versions and exports."""

import json
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.paging import Page, PageRequest
from cybertrace.db.queries import read_one, read_page
from cybertrace.domains.reports.document import Document
from cybertrace.domains.reports.schemas import ExportFile, Report, Snapshot

RULE_VERSION = "1"
SNAPSHOT = "SELECT snapshot_id, status, coverage_complete, created_at FROM reports.snapshots"
REPORT = (
    "SELECT r.report_id, r.snapshot_id, r.version, r.kind, r.released_at,"
    " coalesce((SELECT jsonb_agg(jsonb_build_object('export_id', e.export_id, 'format', e.format,"
    " 'sha256', encode(e.sha256, 'hex'), 'byte_length', e.byte_length) ORDER BY e.format)"
    " FROM reports.exports e WHERE e.report_id = r.report_id), '[]') AS exports"
    " FROM reports.report_versions r"
)


async def list_snapshots(
    connection: AsyncConnection, case_id: UUID, page: PageRequest
) -> Page[Snapshot]:
    query = text(
        f"{SNAPSHOT} WHERE case_id = :case_id ORDER BY created_at, snapshot_id"
        " LIMIT :limit OFFSET :offset"
    )
    return await read_page(connection, query, {"case_id": case_id}, page, Snapshot)


async def find_snapshot(
    connection: AsyncConnection, case_id: UUID, snapshot_id: UUID
) -> Snapshot | None:
    query = text(f"{SNAPSHOT} WHERE case_id = :case_id AND snapshot_id = :id")
    return await read_one(connection, query, {"case_id": case_id, "id": snapshot_id}, Snapshot)


async def list_reports(
    connection: AsyncConnection, case_id: UUID, page: PageRequest
) -> Page[Report]:
    query = text(
        f"{REPORT} WHERE r.case_id = :case_id ORDER BY r.snapshot_id, r.version"
        " LIMIT :limit OFFSET :offset"
    )
    return await read_page(connection, query, {"case_id": case_id}, page, Report)


async def find_report(connection: AsyncConnection, case_id: UUID, report_id: UUID) -> Report | None:
    query = text(f"{REPORT} WHERE r.case_id = :case_id AND r.report_id = :id")
    return await read_one(connection, query, {"case_id": case_id, "id": report_id}, Report)


async def insert_snapshot(
    connection: AsyncConnection,
    case_id: UUID,
    snapshot_id: UUID,
    user_id: UUID,
    document: Document,
    inputs: list[Document],
) -> None:
    """The snapshot, what it covers and its frozen content. `seal_snapshot` finishes it."""
    values = {"case_id": case_id, "id": snapshot_id}
    await connection.execute(
        text(
            "INSERT INTO reports.snapshots (snapshot_id, case_id, inputs_frozen_at, input_count,"
            " rule_version, created_by) VALUES (:id, :case_id, CAST(:at AS text)::timestamptz,"
            " :count, :rule, :user_id)"
        ),
        values
        | {
            "at": document["frozen_at"],
            "count": len(inputs),
            "rule": RULE_VERSION,
            "user_id": user_id,
        },
    )
    await connection.execute(
        text(
            "INSERT INTO reports.snapshot_inputs (case_id, snapshot_id, event_id, text_sha256,"
            " in_case_db, extraction_state, extraction_id)"
            " SELECT :case_id, :id, i.event_id, decode(i.sha256, 'hex'), i.in_case_db, i.state,"
            " i.extraction_id FROM jsonb_to_recordset(CAST(:inputs AS jsonb)) AS i(event_id uuid,"
            " sha256 text, state text, extraction_id uuid, in_case_db boolean)"
        ),
        values | {"inputs": json.dumps(inputs)},
    )
    await connection.execute(
        text(
            "INSERT INTO reports.snapshot_items (case_id, snapshot_id, item_kind, item_id,"
            " item_revision)"
            " SELECT :case_id, :id, 'observation', (o->>'observation_id')::uuid, 0"
            " FROM jsonb_array_elements(CAST(:document AS jsonb)->'observations') o"
            " UNION ALL SELECT :case_id, :id, 'link_version', (l->>'link_id')::uuid,"
            " (l->>'revision')::int"
            " FROM jsonb_array_elements(CAST(:document AS jsonb)->'links') l"
        ),
        values | {"document": json.dumps(document)},
    )
    await connection.execute(
        text(
            "INSERT INTO reports.documents (case_id, snapshot_id, body)"
            " VALUES (:case_id, :id, CAST(:document AS jsonb))"
        ),
        values | {"document": json.dumps(document)},
    )


async def seal_snapshot(
    connection: AsyncConnection, case_id: UUID, snapshot_id: UUID, profiles: list[Document]
) -> None:
    """Pin the profiling runs and profile versions it used. Then it is READY, for good."""
    values = {"case_id": case_id, "id": snapshot_id}
    await connection.execute(
        text(
            "INSERT INTO reports.snapshot_items (case_id, snapshot_id, item_kind, item_id,"
            " item_revision)"
            " SELECT :case_id, :id, p.kind, p.id, p.revision"
            " FROM jsonb_to_recordset(CAST(:profiles AS jsonb))"
            " AS p(kind text, id uuid, revision int)"
        ),
        values | {"profiles": json.dumps(profiles)},
    )
    await connection.execute(
        text("UPDATE reports.snapshots SET status = 'READY' WHERE snapshot_id = :id"), values
    )


async def insert_assessment(
    connection: AsyncConnection,
    case_id: UUID,
    account_id: UUID,
    run_id: UUID,
    snapshot_id: UUID,
    content: str,
) -> int:
    """The agent's category and the profile, both waiting for a person."""
    values = {
        "id": uuid4(),
        "case_id": case_id,
        "account_id": account_id,
        "run_id": run_id,
        "snapshot_id": snapshot_id,
        "content": content,
    }
    await connection.execute(
        text(
            "INSERT INTO intel.assessments (assessment_id, case_id, account_id, category,"
            " rationale, run_id) SELECT :id, :case_id, :account_id,"
            " CAST(:content AS jsonb)->'assessment'->>'category',"
            " CAST(:content AS jsonb)->'assessment'->>'rationale', :run_id"
        ),
        values,
    )
    await connection.execute(
        text(
            "INSERT INTO intel.assessment_support (case_id, assessment_id, observation_id)"
            " SELECT :case_id, :id, item::uuid FROM jsonb_array_elements_text("
            "CAST(:content AS jsonb)->'assessment'->'observation_ids') item"
        ),
        values,
    )
    result = await connection.execute(
        text(
            "INSERT INTO intel.account_profile_versions (case_id, account_id, version,"
            " snapshot_id, content, run_id) SELECT :case_id, :account_id,"
            " coalesce(max(version), 0) + 1, :snapshot_id, CAST(:content AS jsonb), :run_id"
            " FROM intel.account_profile_versions WHERE account_id = :account_id"
            " RETURNING version"
        ),
        values,
    )
    version: int = result.scalar_one()
    return version


async def document(connection: AsyncConnection, case_id: UUID, snapshot_id: UUID) -> Document:
    result = await connection.execute(
        text("SELECT body FROM reports.documents WHERE case_id = :case_id AND snapshot_id = :id"),
        {"case_id": case_id, "id": snapshot_id},
    )
    body: Document = result.scalar_one()
    return body


async def insert_report(
    connection: AsyncConnection, case_id: UUID, report_id: UUID, snapshot_id: UUID, kind: str
) -> None:
    await connection.execute(
        text(
            "INSERT INTO reports.report_versions (report_id, case_id, snapshot_id, version, kind)"
            " SELECT :id, :case_id, :snapshot_id, coalesce(max(version), 0) + 1, :kind"
            " FROM reports.report_versions WHERE snapshot_id = :snapshot_id"
        ),
        {"id": report_id, "case_id": case_id, "snapshot_id": snapshot_id, "kind": kind},
    )


async def insert_export(
    connection: AsyncConnection,
    case_id: UUID,
    report_id: UUID,
    user_id: UUID,
    file_format: str,
    content: bytes,
) -> None:
    export_id = uuid4()
    await connection.execute(
        text(
            "INSERT INTO reports.exports (export_id, case_id, report_id, format, file_ref, sha256,"
            " byte_length, exported_by, content) VALUES (:id, :case_id, :report_id, :format,"
            " :ref, sha256(:content), :length, :user_id, :content)"
        ),
        {
            "id": export_id,
            "case_id": case_id,
            "report_id": report_id,
            "format": file_format,
            "ref": f"db:{export_id}",
            "content": content,
            "length": len(content),
            "user_id": user_id,
        },
    )


async def find_export(
    connection: AsyncConnection, case_id: UUID, export_id: UUID
) -> ExportFile | None:
    query = text(
        "SELECT export_id, report_id, format, sha256, content FROM reports.exports"
        " WHERE case_id = :case_id AND export_id = :id"
    )
    return await read_one(connection, query, {"case_id": case_id, "id": export_id}, ExportFile)


async def release(
    connection: AsyncConnection, report: Report, user_id: UUID, export_id: UUID, sha256: bytes
) -> None:
    values = {
        "id": report.report_id,
        "snapshot_id": report.snapshot_id,
        "user_id": user_id,
        "ref": f"db:{export_id}",
        "sha256": sha256,
    }
    await connection.execute(
        text(
            "UPDATE reports.report_versions SET released_by = :user_id, released_at = now(),"
            " rendered_ref = :ref, content_sha256 = :sha256 WHERE report_id = :id"
        ),
        values,
    )
    await connection.execute(
        text(
            "UPDATE reports.snapshots SET status = 'RELEASED'"
            " WHERE snapshot_id = :snapshot_id AND status = 'READY'"
        ),
        values,
    )
