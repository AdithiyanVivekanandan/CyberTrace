"""Step 15: a file is evidence, with a digest, before it is read. Findings point into it."""

import hashlib
from uuid import UUID

import httpx
import pytest

from tests.conftest import PostgresServer
from tests.integration.evidence import relay_all
from tests.integration.intake.conftest import SECRET
from tests.integration.scene import Scene, add_scene
from tests.integration.worker.harness import Steps, drain, jobs, rows, runs
from tests.unit.pdfs import encrypted_pdf, pdf

PAGES = ("First page", "Call 98765 43210")
ALLOWED = {"Authorization": f"Bearer {SECRET}"}


def live_scene(server: PostgresServer) -> Scene:
    """A case in the live workspace, so nothing in it is simulated."""
    return add_scene(server, "telegram", "webhook")


def send(
    intake_url: str, case_id: UUID | str, data: bytes, headers: dict[str, str]
) -> httpx.Response:
    url = f"{intake_url}/intake/documents?case_id={case_id}"
    return httpx.post(url, content=data, headers=headers, timeout=60)


def events(scene: Scene) -> list[tuple]:  # type: ignore[type-arg]
    with scene.evidence_db() as evidence:
        return evidence.execute(
            "SELECT e.revision, e.kind, e.origin, e.direction, e.canonical_text, e.provider,"
            " r.environment, r.raw_bytes, r.sha256, r.media_type, e.event_id"
            " FROM capture.events e JOIN capture.receipts r ON r.receipt_id = e.first_receipt_id"
            " WHERE e.case_id = %s ORDER BY e.revision",
            (scene.case_id,),
        ).fetchall()


def count(scene: Scene, table: str) -> int:
    """Rows of the evidence table that belong to the connections of this scene's tenant."""
    with scene.case_db() as case:
        found = case.execute(
            "SELECT connection_id FROM channel.connections WHERE tenant_id = %s", (scene.tenant_id,)
        ).fetchall()
    with scene.evidence_db() as evidence:
        row = evidence.execute(
            f"SELECT count(*) FROM capture.{table} WHERE connection_id = ANY (%s)",  # noqa: S608
            ([connection[0] for connection in found],),
        ).fetchone()
    assert row
    return int(row[0])


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": SECRET}]
)
def test_intake_takes_nothing_without_its_secret(
    migrated_server: PostgresServer, intake_url: str, headers: dict[str, str]
) -> None:
    scene = live_scene(migrated_server)
    assert send(intake_url, scene.case_id, pdf("x"), headers).status_code == 401
    assert count(scene, "receipts") == 0


def test_an_upload_becomes_evidence_and_findings_with_page_and_span(
    migrated_server: PostgresServer, intake_url: str, steps: Steps
) -> None:
    scene = live_scene(migrated_server)
    data = pdf(*PAGES)
    answer = send(intake_url, scene.case_id, data, ALLOWED)
    assert answer.status_code == 200, answer.text
    assert answer.json()["pages"] == 2
    file, text = events(scene)
    content = "\f".join(PAGES)
    assert file[:7] == (
        1,
        "document_uploaded",
        "investigator",
        "none",
        None,
        "upload",
        "authorized_test",
    )
    assert text[:7] == (
        2,
        "document_uploaded",
        "system",
        "none",
        content,
        "upload",
        "authorized_test",
    )
    assert (bytes(file[7]), bytes(file[8]), file[9]) == (
        data,
        hashlib.sha256(data).digest(),
        "application/pdf",
    )
    relay_all(migrated_server)
    drain(migrated_server, steps)
    found = rows(
        scene,
        "SELECT o.raw_value, s.event_id, s.page, s.start_cp, s.end_cp, s.source_kind"
        " FROM intel.observations o JOIN intel.observation_sources s USING (observation_id)"
        " WHERE o.case_id = %s",
    )
    [(raw, event_id, page, start, end, kind)] = found
    assert (event_id, page, kind, content[start:end]) == (text[10], 2, "document", raw)
    assert raw == "98765 43210"
    assert [(agent, outcome) for agent, _, _, outcome, _ in runs(scene)] == [
        ("document_analysis", "ok")
    ]


def test_a_document_of_a_simulation_case_is_labelled_simulated(
    migrated_server: PostgresServer, intake_url: str
) -> None:
    scene = add_scene(migrated_server)
    assert send(intake_url, scene.case_id, pdf("x"), ALLOWED).status_code == 200
    assert {(event[5], event[6]) for event in events(scene)} == {("simulated", "simulated")}


def test_a_renamed_image_is_refused_and_not_stored(
    migrated_server: PostgresServer, intake_url: str
) -> None:
    scene = live_scene(migrated_server)
    image = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
    headers = ALLOWED | {"Content-Type": "application/pdf"}
    answer = send(intake_url, scene.case_id, image, headers)
    assert (answer.status_code, answer.json()["reason"]) == (422, "NOT_A_PDF")
    assert (count(scene, "receipts"), count(scene, "events"), count(scene, "rejections")) == (
        0,
        0,
        1,
    )


def test_the_same_file_again_is_not_stored_twice(
    migrated_server: PostgresServer, intake_url: str
) -> None:
    scene = live_scene(migrated_server)
    data = pdf("once")
    first = send(intake_url, scene.case_id, data, ALLOWED).json()
    again = send(intake_url, scene.case_id, data, ALLOWED).json()
    assert (again["event_id"], again["text_event_id"]) == (
        first["event_id"],
        first["text_event_id"],
    )
    assert (count(scene, "receipts"), count(scene, "events")) == (1, 2)


def test_a_file_that_cannot_be_read_stays_as_evidence(
    migrated_server: PostgresServer, intake_url: str, steps: Steps
) -> None:
    scene = live_scene(migrated_server)
    data = encrypted_pdf()
    answer = send(intake_url, scene.case_id, data, ALLOWED)
    assert (answer.status_code, answer.json()["reason"]) == (422, "ENCRYPTED")
    [file] = events(scene)
    assert (file[0], bytes(file[7]), str(file[10])) == (1, data, answer.json()["event_id"])
    again = send(intake_url, scene.case_id, data, ALLOWED)
    assert (again.json()["reason"], count(scene, "receipts")) == ("UNREADABLE", 1)
    relay_all(migrated_server)
    drain(migrated_server, steps)
    assert [job[0] for job in jobs(scene)] == ["COMPLETE"]
    assert runs(scene) == []


@pytest.mark.parametrize(
    "case_id", ["../../etc/passwd", "", "00000000-0000-0000-0000-000000000000"]
)
def test_only_an_open_case_can_receive_a_file(intake_url: str, case_id: str) -> None:
    answer = send(intake_url, case_id, pdf("x"), ALLOWED)
    assert answer.status_code == 422
    assert answer.json()["reason"] in ("BAD_REQUEST", "NO_CASE")
