import json
import os
import subprocess
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).parents[2]


def compose(
    env_file: Path, *arguments: str, stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("POSTGRES_", "COMPOSE_"))}
    return subprocess.run(
        ["docker", "compose", "--env-file", str(env_file), *arguments],
        cwd=ROOT,
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=150,
        check=False,
    )


def compose_config(env_file: Path) -> subprocess.CompletedProcess[str]:
    return compose(env_file, "config", "--format", "json")


def test_blank_password_from_example_file_is_refused() -> None:
    result = compose_config(ROOT / ".env.example")
    assert result.returncode != 0
    assert "POSTGRES_PASSWORD" in result.stderr


def test_postgres_is_bound_to_localhost_only(tmp_path: Path) -> None:
    env_file = tmp_path / "env"
    env_file.write_text("POSTGRES_PASSWORD=fake\nPOSTGRES_PORT=\n")
    result = compose_config(env_file)
    assert result.returncode == 0, result.stderr
    ports = json.loads(result.stdout)["services"]["postgres"]["ports"]
    assert [(port["host_ip"], port["published"]) for port in ports] == [("127.0.0.1", "5432")]


def test_slow_queries_are_logged_without_values_and_errors_are_not(tmp_path: Path) -> None:
    env_file = tmp_path / "env"
    env_file.write_text("POSTGRES_PASSWORD=fake\nPOSTGRES_PORT=0\n")
    project = f"--project-name=cybertrace-test-{uuid4().hex}"
    slow_query = "SELECT pg_sleep(0.6), $1::text \\bind 'planted-value' \\g\n"
    failing_query = "SELECT 'planted-value'::int;\n"
    psql = ["exec", "-T", "postgres", "psql", "-X", "-U", "postgres"]
    try:
        started = compose(env_file, project, "up", "--detach", "--wait", "--wait-timeout", "90")
        assert started.returncode == 0, started.stderr
        queries = compose(env_file, project, *psql, stdin=slow_query + failing_query)
        assert "invalid input syntax" in queries.stderr
        compose(env_file, project, "stop", "postgres")
        logs = compose(env_file, project, "logs", "postgres").stdout
    finally:
        compose(env_file, project, "down", "--volumes")
    assert "duration: " in logs
    assert "pg_sleep(0.6)" in logs
    assert "ERROR" not in logs
    assert "planted-value" not in logs
