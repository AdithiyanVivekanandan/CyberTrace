"""Step 19: a member asks for a report, the worker writes it, the lead releases and downloads it."""

import hashlib

from tests.conftest import PostgresServer
from tests.integration.api.test_review_api import Screen, code, people, screen
from tests.integration.worker.harness import drain, real_steps

__all__ = ["people", "screen"]


def test_a_report_is_written_released_and_downloaded(
    screen: Screen, migrated_server: PostgresServer
) -> None:
    requested = screen.post("/snapshots", {})
    assert requested.status_code == 202, requested.text
    snapshot_id = requested.json()["job_id"]
    drain(migrated_server, real_steps())
    assert screen.get(f"/snapshots/{snapshot_id}").json()["status"] == "READY"

    asked = screen.post(f"/snapshots/{snapshot_id}/reports", {})
    assert asked.status_code == 202, asked.text
    drain(migrated_server, real_steps())
    report_id = asked.json()["job_id"]
    [report] = [r for r in screen.items("/reports") if r["report_id"] == report_id]
    exports = report["exports"]
    assert isinstance(exports, list)
    assert len(exports) == 5
    for export in exports:
        download = screen.get(f"/exports/{export['export_id']}")
        assert download.headers["content-disposition"].startswith("attachment;")
        assert hashlib.sha256(download.content).hexdigest() == export["sha256"]

    if report["kind"] == "partial_preview":
        refused = screen.post(f"/reports/{report_id}/release", {})
        assert code(refused) == "INVALID_TRANSITION"
    else:
        released = screen.post(f"/reports/{report_id}/release", {})
        assert released.status_code == 200, released.text
        assert released.json()["released_at"]
        assert screen.get(f"/snapshots/{snapshot_id}").json()["status"] == "RELEASED"
