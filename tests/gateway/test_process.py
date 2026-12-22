"""The gateway and the benchmark as commands."""

import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

from tests.gateway.fake_model import FakeModel
from tests.serving import serve


def free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        return int(listener.getsockname()[1])


def test_the_gateway_starts_answers_and_stops() -> None:
    port = free_port()
    settings = {"CYBERTRACE_ENVIRONMENT": "dev", "CYBERTRACE_GATEWAY_PORT": str(port)}
    process = subprocess.Popen(
        [sys.executable, "-m", "cybertrace.gateway"], env=settings, stdout=subprocess.PIPE
    )
    with process:
        try:
            deadline = time.monotonic() + 20
            while True:
                try:
                    answer = httpx.get(f"http://127.0.0.1:{port}/v1/status")
                    break
                except httpx.ConnectError:
                    assert process.poll() is None
                    assert time.monotonic() < deadline
                    time.sleep(0.05)
            assert answer.json() == {"in_flight": 0, "waiting": 0, "capacity": 50}
            process.send_signal(signal.SIGTERM)
            assert process.wait(timeout=20) in (0, -signal.SIGTERM)
        finally:
            process.kill()


def test_wrong_settings_are_named_without_their_value() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "cybertrace.gateway"],
        env={"CYBERTRACE_ENVIRONMENT": "dev", "CYBERTRACE_MODEL_URL": "https://planted.example"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1
    assert result.stderr == "Cannot start. CYBERTRACE_MODEL_URL: invalid value\n"


def test_the_benchmark_counts_what_the_model_misses(tmp_path: Path) -> None:
    model = FakeModel(replies=['{"mentions": []}'])
    with serve(model.app()) as url:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "cybertrace.gateway.benchmark",
                "--rounds=1",
                f"--output={tmp_path}",
            ],
            env={"CYBERTRACE_MODEL_URL": url + "/v1", "CYBERTRACE_MODEL_NAME": "org/fake:1"},
            capture_output=True,
            text=True,
            timeout=60,
        )
    assert result.returncode == 0, result.stderr
    [file] = tmp_path.iterdir()
    text = file.read_text(encoding="utf-8")
    assert file.name.endswith("-org-fake-1.md")
    assert "| Valid at the first try | 8 of 8 (100%) |" in text
    assert "| Values found (recall) | 0 of 10 (0%) |" in text
    assert model.most_running <= 4
