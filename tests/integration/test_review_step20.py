"""Restore must leave any previously approved outbound work for a person to reconcile."""

import subprocess
from pathlib import Path

from tests.conftest import PostgresServer, start_postgres
from tests.integration.dispatch.harness import proposals, proposed_scene

ROOT = Path(__file__).resolve().parents[2]


def run_script(name: str, *args: str) -> str:
    result = subprocess.run(
        [str(ROOT / "scripts" / name), *args],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_restore_does_not_keep_a_previously_approved_draft_sendable(
    migrated_server: PostgresServer, tmp_path: Path
) -> None:
    scene = proposed_scene(migrated_server)
    with scene.case_db() as admin:
        admin.execute(
            "UPDATE chat.proposals SET status = 'ALLOWED' WHERE case_id = %s", (scene.case_id,)
        )
    assert proposals(scene) == ["ALLOWED"]
    backup = run_script(
        "backup.sh", scene.server.container, str(tmp_path), str(tmp_path / "checkpoint.json")
    )
    with start_postgres() as clean:
        run_script("restore.sh", clean.container, backup)
        restored = PostgresServer(clean.port, scene.server.superuser_password, clean.container)
        with restored.connect_as_superuser("case_db") as admin:
            row = admin.execute(
                "SELECT status FROM chat.proposals WHERE case_id = %s", (scene.case_id,)
            ).fetchone()
        assert row is not None
        assert row[0] != "ALLOWED"
