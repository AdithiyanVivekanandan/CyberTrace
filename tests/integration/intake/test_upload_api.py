"""Step 15: who may upload, what the dashboard is told, and what a file name cannot do."""

import asyncio
from uuid import uuid4

import httpx
import pytest
from pydantic import JsonValue, SecretStr

from cybertrace.core.intake import MAX_DOCUMENT_BYTES, IntakeClient, IntakeError
from tests.integration.api.conftest import Api
from tests.integration.api.world import send
from tests.integration.intake.test_sources import live_case, scene_of
from tests.integration.worker.harness import rows
from tests.unit.pdfs import encrypted_pdf, pdf


def upload(api: Api, case_id: str, token: str, data: bytes, query: str = "") -> httpx.Response:
    headers = api.cookie(token) | {
        "Content-Type": "application/pdf",
        "Content-Disposition": 'attachment; filename="../../etc/passwd"',
    }
    url = f"/v1/cases/{case_id}/uploads{query}"
    return api.client.post(url, content=data, headers=headers)


def test_a_member_uploads_and_no_file_name_is_kept(api: Api) -> None:
    case_id, token = live_case(api)
    answer = upload(api, case_id, token, pdf("one", "two"), "?filename=../../etc/passwd")
    assert answer.status_code == 202, answer.text
    assert answer.json()["pages"] == 2
    scene = scene_of(api, case_id)
    with scene.evidence_db() as evidence:
        stored = evidence.execute(
            "SELECT e.provider_event_id, e.element_path, a.storage_ref FROM capture.events e"
            " LEFT JOIN capture.artifacts a USING (event_id) WHERE e.case_id = %s",
            (scene.case_id,),
        ).fetchall()
    assert len(stored) == 2
    assert "passwd" not in str(stored)
    audited = rows(
        scene,
        "SELECT actor_kind, target_id::text FROM audit.journal"
        " WHERE case_id = %s AND action = 'document.upload'",
    )
    assert audited == [("user", answer.json()["event_id"])]


def test_only_a_member_of_the_case_may_upload(api: Api) -> None:
    case_id, _ = live_case(api)
    stranger = api.log_in(api.add_user())
    assert upload(api, case_id, stranger, pdf("x")).status_code == 403
    assert upload(api, str(uuid4()), stranger, pdf("x")).status_code == 403


def test_a_refused_file_says_why(api: Api) -> None:
    case_id, token = live_case(api)
    image = upload(api, case_id, token, b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)
    assert image.status_code == 422
    assert image.json()["error"]["details"] == {"reason": "NOT_A_PDF"}
    locked = upload(api, case_id, token, encrypted_pdf())
    assert locked.status_code == 422
    assert locked.json()["error"]["details"]["reason"] == "ENCRYPTED"
    assert locked.json()["error"]["details"]["event_id"]  # The original is kept.


def test_a_file_over_the_limit_is_refused(api: Api) -> None:
    case_id, token = live_case(api)
    large = b"%PDF-" + b"0" * MAX_DOCUMENT_BYTES
    answer = upload(api, case_id, token, large)
    assert (answer.status_code, answer.json()["error"]["code"]) == (413, "BODY_TOO_LARGE")


def test_the_larger_limit_is_only_for_uploads(api: Api) -> None:
    case_id, token = live_case(api)
    body: JsonValue = {"url": "https://shop.example/" + "a" * 2_000_000}
    assert send(api, token, "POST", f"/v1/cases/{case_id}/sources", body).status_code == 413


def test_an_intake_that_cannot_be_reached_is_reported_as_unavailable() -> None:
    async def upload_to_nothing() -> None:
        async with httpx.AsyncClient() as http:
            client = IntakeClient(http, "http://127.0.0.1:1", SecretStr("x"))
            await client.fetch_source(uuid4())

    with pytest.raises(IntakeError) as failed:
        asyncio.run(upload_to_nothing())
    assert (failed.value.reason, failed.value.retry) == ("UNAVAILABLE", True)
