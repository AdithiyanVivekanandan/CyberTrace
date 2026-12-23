"""Step 19 (IT14, IT17): a report is built from a frozen snapshot, and every statement in it can be
followed back to its evidence.
"""

import csv
import hashlib
import io
import json
import zipfile
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from cybertrace.core.errors import AppError
from cybertrace.domains.reports import render
from cybertrace.domains.reports.schemas import ExportFile
from cybertrace.domains.reports.service import checked
from tests.conftest import PostgresServer
from tests.integration.dispatch.harness import change
from tests.integration.scene import Scene
from tests.integration.worker.harness import approved_scene, drain, jobs, real_steps, rows, say

TAMIL = "என் UPI fraud.test@okbank <b>இப்போது</b> அனுப்புங்கள்"
FORMULA = "=HYPERLINK(1) pay to fraud.test@okbank"


def queue(scene: Scene, job_type: str, **payload: str) -> None:
    body = json.dumps({"user_id": str(scene.user_id), **payload})
    with scene.case_db() as admin:
        admin.execute(
            "INSERT INTO work.jobs (job_id, case_id, job_type, work_key, payload)"
            " VALUES (%s, %s, %s, %s, %s)",
            (uuid4(), scene.case_id, job_type, f"{job_type}:{uuid4()}", body),
        )


def reported(server: PostgresServer) -> Scene:
    """A conversation, its snapshot and the files of one report."""
    scene = approved_scene(server)
    change(scene, "UPDATE control.engagements SET reply_allowed = false WHERE case_id = %s")
    say(server, scene, TAMIL, FORMULA)
    drain(server, real_steps())
    queue(scene, "profile")
    drain(server, real_steps())
    [(snapshot_id,)] = rows(scene, "SELECT snapshot_id FROM reports.snapshots WHERE case_id = %s")
    queue(scene, "report", snapshot_id=str(snapshot_id))
    drain(server, real_steps())
    return scene


def files(scene: Scene) -> dict[str, bytes]:
    found = rows(scene, "SELECT format, content, sha256 FROM reports.exports WHERE case_id = %s")
    assert all(hashlib.sha256(content).digest() == digest for _, content, digest in found)
    return {name: bytes(content) for name, content, _ in found}


def test_a_report_is_complete_cited_and_stable(migrated_server: PostgresServer) -> None:
    scene = reported(migrated_server)

    assert [job for job in jobs(scene) if job[0] != "COMPLETE"] == []
    assert rows(
        scene, "SELECT kind, released_at FROM reports.report_versions WHERE case_id = %s"
    ) == [("final", None)]
    made = files(scene)
    assert set(made) == {"pdf", "csv", "xlsx", "json", "evidence_zip"}
    found = json.loads(made["json"])

    events = {message["event_id"] for message in found["messages"]}
    observations = {o["observation_id"]: o for o in found["observations"]}
    assert observations
    stored = {str(r[0]) for r in rows(scene, "SELECT event_id FROM work.inbox WHERE case_id = %s")}
    assert events <= stored
    for observation in observations.values():
        assert observation["event_ids"]
        assert set(observation["event_ids"]) <= events
    for link in found["links"]:
        assert set(link["observation_ids"]) <= set(observations)
    assert {TAMIL, FORMULA} <= {message["text"] for message in found["messages"]}

    # Rendering reads only the stored document: the same bytes again, whatever has happened since.
    say(migrated_server, scene, "a later message with other@okbank")
    drain(migrated_server, real_steps())
    assert render.as_json(found) == made["json"]
    for name, again in [("pdf", render.as_pdf), ("csv", render.as_csv), ("xlsx", render.as_xlsx)]:
        assert again(found) == made[name], name


def test_spreadsheets_never_run_participant_text(migrated_server: PostgresServer) -> None:
    made = files(reported(migrated_server))

    cells = [v for row in csv.reader(io.StringIO(made["csv"].decode("utf-8-sig"))) for v in row]
    assert "'" + FORMULA in cells
    assert FORMULA not in cells
    book = load_workbook(io.BytesIO(made["xlsx"]))
    values = [cell for sheet in book for row in sheet.iter_rows() for cell in row]
    assert not [cell for cell in values if cell.data_type == "f"]
    assert made["pdf"].startswith(b"%PDF")


def test_the_evidence_package_matches_its_manifest(migrated_server: PostgresServer) -> None:
    made = files(reported(migrated_server))

    with zipfile.ZipFile(io.BytesIO(made["evidence_zip"])) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert set(archive.namelist()) == {"manifest.json", *manifest["sha256"]}
        for name, digest in manifest["sha256"].items():
            assert hashlib.sha256(archive.read(name)).hexdigest() == digest
        assert any(name.startswith("originals/") for name in manifest["sha256"])


def test_a_changed_export_fails_its_digest_check() -> None:
    export = ExportFile(
        export_id=uuid4(),
        report_id=uuid4(),
        format="csv",
        sha256=hashlib.sha256(b"as made").digest(),
        content=b"changed",
    )
    with pytest.raises(AppError, match="INVALID_TRANSITION"):
        checked(export)
