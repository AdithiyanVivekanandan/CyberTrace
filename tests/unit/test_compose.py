import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).parents[2]


def compose_config(env_file: Path) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("POSTGRES_")}
    command = ["docker", "compose", "--env-file", str(env_file), "config", "--format", "json"]
    return subprocess.run(
        command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=30, check=False
    )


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
