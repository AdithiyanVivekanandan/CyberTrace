"""A report cannot claim complete coverage while captured evidence waits for the relay."""

from io import BytesIO

from pypdf import PdfReader

from tests.conftest import PostgresServer
from tests.integration.evidence import add_event
from tests.integration.worker.harness import approved_scene, drain, real_steps, rows
from tests.integration.worker.test_reports import files, queue, reported


def test_snapshot_with_unrelayed_evidence_is_not_complete(
    migrated_server: PostgresServer,
) -> None:
    scene = approved_scene(migrated_server)
    event_id = add_event(scene, "Captured before the snapshot")
    assert rows(scene, "SELECT event_id FROM work.inbox WHERE case_id = %s") == []
    queue(scene, "profile")
    drain(migrated_server, real_steps())
    complete = rows(scene, "SELECT coverage_complete FROM reports.snapshots WHERE case_id = %s")
    assert complete == [(False,)], f"Snapshot did not account for {event_id}"


def test_snapshot_pins_the_profile_run_it_used(migrated_server: PostgresServer) -> None:
    scene = reported(migrated_server)
    runs = rows(
        scene,
        "SELECT run_id FROM intel.account_profile_versions WHERE case_id = %s",
    )
    assert runs, "the fixture must actually produce a profile"
    pinned = rows(
        scene,
        "SELECT item_id FROM reports.snapshot_items WHERE case_id = %s AND item_kind = 'agent_run'",
    )
    assert set(runs) <= set(pinned)


def test_pdf_evidence_citations_open_their_source(migrated_server: PostgresServer) -> None:
    scene = reported(migrated_server)
    reports = files(scene)
    pdf = PdfReader(BytesIO(reports["pdf"]))
    assert any(
        annotation.get_object().get("/Subtype") == "/Link"
        for page in pdf.pages
        for annotation in page.get("/Annots", [])
    ), "The PDF should let a reader open the original evidence referenced by a finding"
