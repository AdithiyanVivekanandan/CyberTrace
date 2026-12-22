import os
import subprocess
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

ROOT = Path(__file__).parents[2]


def test_postgres_error_log_omits_invalid_parameter(tmp_path: Path) -> None:
    # A unique project owns this server and its volume. Only the fixture env file is used.
    env_file = tmp_path / "config"
    env_file.write_text("POSTGRES_PASSWORD=fixture-only\nPOSTGRES_PORT=0\n")
    command = [
        "docker",
        "compose",
        "--env-file",
        str(env_file),
        "-p",
        f"review-{uuid4().hex}",
        "-f",
        str(ROOT / "compose.yaml"),
    ]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("POSTGRES_", "COMPOSE_"))}

    def compose(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*command, *args], env=env, capture_output=True, timeout=150, text=True, check=check
        )

    try:
        compose("up", "-d", "--wait", "--wait-timeout", "90")
        port = int(compose("port", "postgres", "5432").stdout.rsplit(":", 1)[1])
        with (
            psycopg.connect(
                host="127.0.0.1",
                port=port,
                user="postgres",
                password="fixture-only",  # noqa: S106 - disposable test server
                connect_timeout=5,
                autocommit=True,
            ) as connection,
            pytest.raises(psycopg.errors.InvalidTextRepresentation),
        ):
            connection.execute("SELECT %s::integer", ("private-fixture-value",))
        compose("stop", "postgres")
        logs = compose("logs", "postgres")
        assert "private-fixture-value" not in logs.stdout + logs.stderr
    finally:
        compose("down", "-v")
