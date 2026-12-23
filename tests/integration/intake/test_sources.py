"""Step 15: an approved page becomes evidence before an agent sees it, and only while approved."""

from uuid import UUID, uuid4

import httpx
from pydantic import JsonValue

from tests.conftest import PostgresServer
from tests.integration.api.conftest import Api
from tests.integration.api.world import send
from tests.integration.evidence import relay_all
from tests.integration.intake.conftest import SECRET, Site
from tests.integration.scene import Scene
from tests.integration.worker.harness import Steps, drain, rows, runs

ALLOWED = {"Authorization": f"Bearer {SECRET}"}


def live_case(api: Api) -> tuple[str, str]:
    """A case made over the API, and the token of its lead."""
    token = api.log_in(api.add_user())
    new: JsonValue = {"case_ref": f"S-{uuid4()}", "title": "Sources", "workspace": "live"}
    answer = send(api, token, "POST", "/v1/cases", new)
    assert answer.status_code == 201, answer.text
    return str(answer.json()["case_id"]), token


def request_source(api: Api, case_id: str, token: str, url: str) -> str:
    answer = send(api, token, "POST", f"/v1/cases/{case_id}/sources", {"url": url})
    assert answer.status_code == 201, answer.text
    assert answer.json()["approved_at"] is None
    return str(answer.json()["source_id"])


def act(api: Api, case_id: str, token: str, source_id: str, action: str) -> None:
    answer = send(api, token, "POST", f"/v1/cases/{case_id}/sources/{source_id}/{action}")
    assert answer.status_code == 200, answer.text


def scene_of(api: Api, case_id: str) -> Scene:
    """Only what the helpers that look at a case need."""
    with api.admin() as admin:
        row = admin.execute(
            "SELECT tenant_id, created_by FROM control.cases WHERE case_id = %s", (case_id,)
        ).fetchone()
    assert row
    unused = uuid4()
    return Scene(api.database, row[0], row[1], UUID(case_id), unused, unused, unused, unused, "")


def fetch_jobs(scene: Scene) -> list[tuple]:  # type: ignore[type-arg]
    return rows(
        scene,
        "SELECT status, last_error_code FROM work.jobs"
        " WHERE case_id = %s AND job_type = 'source_fetch'",
    )


def stored_pages(scene: Scene) -> list[tuple]:  # type: ignore[type-arg]
    with scene.evidence_db() as evidence:
        return evidence.execute(
            "SELECT kind, origin, provider, canonical_text, provider_message_ref"
            " FROM capture.events WHERE case_id = %s",
            (scene.case_id,),
        ).fetchall()


def test_an_approved_page_is_evidence_and_then_read_by_the_collection_agent(
    api: Api, site: Site, steps: Steps, migrated_server: PostgresServer
) -> None:
    case_id, token = live_case(api)
    source_id = request_source(api, case_id, token, f"{site.url}/offer")
    act(api, case_id, token, source_id, "approve")
    scene = scene_of(api, case_id)
    drain(migrated_server, steps)
    assert fetch_jobs(scene) == [("COMPLETE", None)]
    [(kind, origin, provider, content, reference)] = stored_pages(scene)
    assert (kind, origin, provider, reference) == ("page_snapshot", "system", "website", source_id)
    assert content == "Shop\nCall our desk on 98765 43210"  # The script is not part of the text.
    relay_all(migrated_server)
    drain(migrated_server, steps)
    found = rows(
        scene,
        "SELECT o.raw_value, s.source_kind, s.start_cp, s.end_cp FROM intel.observations o"
        " JOIN intel.observation_sources s USING (observation_id) WHERE o.case_id = %s",
    )
    [(raw, source_kind, start, end)] = found
    assert (source_kind, content[start:end]) == ("web_page", raw)
    assert [(agent, outcome) for agent, _, _, outcome, _ in runs(scene)] == [("collection", "ok")]


def test_a_source_revoked_while_its_job_waits_is_not_fetched(
    api: Api, site: Site, steps: Steps, migrated_server: PostgresServer
) -> None:
    case_id, token = live_case(api)
    source_id = request_source(api, case_id, token, f"{site.url}/revoked-before")
    act(api, case_id, token, source_id, "approve")
    act(api, case_id, token, source_id, "revoke")
    drain(migrated_server, steps)
    scene = scene_of(api, case_id)
    assert fetch_jobs(scene) == [("COMPLETE", None)]
    assert "revoked-before" not in site.visits
    assert stored_pages(scene) == []


def test_a_page_of_a_source_revoked_after_the_fetch_reaches_no_agent(
    api: Api, site: Site, steps: Steps, migrated_server: PostgresServer
) -> None:
    case_id, token = live_case(api)
    source_id = request_source(api, case_id, token, f"{site.url}/revoked-after")
    act(api, case_id, token, source_id, "approve")
    drain(migrated_server, steps)
    act(api, case_id, token, source_id, "revoke")
    relay_all(migrated_server)
    drain(migrated_server, steps)
    scene = scene_of(api, case_id)
    assert len(stored_pages(scene)) == 1
    assert runs(scene) == []


def test_intake_refuses_a_source_that_is_not_approved(
    api: Api, site: Site, intake_url: str
) -> None:
    case_id, token = live_case(api)
    source_id = request_source(api, case_id, token, f"{site.url}/not-approved")
    answer = httpx.post(f"{intake_url}/intake/sources/{source_id}", headers=ALLOWED)
    assert (answer.status_code, answer.json()["reason"]) == (422, "NOT_APPROVED")
    assert "not-approved" not in site.visits


def test_a_page_that_redirects_inside_fails_for_good(
    api: Api, site: Site, steps: Steps, migrated_server: PostgresServer
) -> None:
    case_id, token = live_case(api)
    source_id = request_source(api, case_id, token, f"{site.url}/inward")
    act(api, case_id, token, source_id, "approve")
    drain(migrated_server, steps)
    scene = scene_of(api, case_id)
    assert fetch_jobs(scene) == [("FAILED", "BLOCKED_ADDRESS")]
    assert stored_pages(scene) == []


def test_a_failing_intake_is_tried_again(
    api: Api, site: Site, steps: Steps, migrated_server: PostgresServer
) -> None:
    """The site is down for a moment: the job waits instead of failing for good."""
    case_id, token = live_case(api)
    source_id = request_source(api, case_id, token, f"{site.url}/busy")
    act(api, case_id, token, source_id, "approve")
    drain(migrated_server, steps)
    assert fetch_jobs(scene_of(api, case_id)) == [("RETRY_WAIT", "HTTP_503")]


def test_a_page_that_cannot_be_read_is_kept_and_reaches_no_agent(
    api: Api, site: Site, steps: Steps, migrated_server: PostgresServer
) -> None:
    case_id, token = live_case(api)
    source_id = request_source(api, case_id, token, f"{site.url}/endless")
    act(api, case_id, token, source_id, "approve")
    drain(migrated_server, steps)
    scene = scene_of(api, case_id)
    assert fetch_jobs(scene) == [("FAILED", "TOO_MUCH_TEXT")]
    [(kind, _, _, content, reference)] = stored_pages(scene)
    assert (kind, content, reference) == ("page_snapshot", None, source_id)
    relay_all(migrated_server)
    drain(migrated_server, steps)
    assert runs(scene) == []
