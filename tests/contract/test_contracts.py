import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from cybertrace_contracts import agents
from cybertrace_contracts.__main__ import problems
from cybertrace_contracts.registry import (
    CONTRACTS,
    FOLDER,
    load_fixtures,
    schema_path,
    schema_text,
)
from pydantic import JsonValue

VALID = [
    pytest.param(name, example["data"], id=f"{name}: {example['name']}")
    for name in CONTRACTS
    for example in load_fixtures(name)["valid"]
]
INVALID = [
    pytest.param(name, example["data"], example["reason"], id=f"{name}: {example['name']}")
    for name in CONTRACTS
    for example in load_fixtures(name)["invalid"]
]


@pytest.mark.parametrize(("name", "data"), VALID)
def test_valid_fixture_parses_and_survives_a_round_trip(name: str, data: JsonValue) -> None:
    contract = CONTRACTS[name]
    parsed = contract.model_validate_json(json.dumps(data))
    assert contract.model_validate_json(parsed.model_dump_json()) == parsed


@pytest.mark.parametrize(("name", "data", "reason"), INVALID)
def test_invalid_fixture_fails_only_for_its_stated_reason(
    name: str, data: JsonValue, reason: str
) -> None:
    found = problems(name, json.dumps(data))
    assert found
    assert all(reason in problem for problem in found), found


def test_every_fixture_file_is_used_and_labelled_simulated() -> None:
    assert {path.stem for path in (FOLDER / "fixtures").glob("*")} == set(CONTRACTS)
    assert {load_fixtures(name)["environment"] for name in CONTRACTS} == {"simulated"}
    for name in CONTRACTS:
        for example in load_fixtures(name)["valid"]:
            assert '"authorized_test"' not in json.dumps(example)


@pytest.mark.parametrize("name", CONTRACTS)
def test_exported_schema_is_current(name: str) -> None:
    """If this fails, run: uv run cybertrace-contracts schemas"""
    assert schema_path(name).read_text(encoding="utf-8") == schema_text(name)


def test_no_schema_is_left_over() -> None:
    assert {path.stem for path in (FOLDER / "schemas").glob("*")} == set(CONTRACTS)


def test_agent_requests_and_results_carry_a_schema_version() -> None:
    exchanges = [model for model in CONTRACTS.values() if model.__module__ == agents.__name__]
    assert len(exchanges) == 8
    for exchange in exchanges:
        for part in ("request", "result"):
            annotation = exchange.model_fields[part].annotation
            assert isinstance(annotation, type)
            assert "schema_version" in annotation.model_fields


def test_package_works_without_the_backend_a_database_or_langgraph() -> None:
    script = (
        "import sys, cybertrace_contracts.__main__\n"
        "bad = {'cybertrace', 'sqlalchemy', 'psycopg', 'alembic', 'langgraph', 'fastapi'}\n"
        "sys.exit(' '.join(bad & {name.split('.')[0] for name in sys.modules}) or None)"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=30, check=False
    )
    assert result.returncode == 0, result.stderr


def run_check(file: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "cybertrace_contracts", "check", "extraction", str(file)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_check_command_reports_problems_without_the_text(tmp_path: Path) -> None:
    file = tmp_path / "output.json"
    fixtures = load_fixtures("extraction")
    file.write_text(json.dumps(fixtures["valid"][0]["data"]), encoding="utf-8")
    good = run_check(file)
    assert (good.returncode, good.stdout) == (0, "valid extraction\n")
    file.write_text(json.dumps(fixtures["invalid"][0]["data"]), encoding="utf-8")
    bad = run_check(file)
    assert bad.returncode == 1
    assert "the span does not match the text" in bad.stdout
    assert "98765" not in bad.stdout + bad.stderr


@pytest.mark.parametrize("content", [b"\xff", b"{", b""])
def test_check_command_handles_a_broken_file(tmp_path: Path, content: bytes) -> None:
    file = tmp_path / "output.json"
    file.write_bytes(content)
    result = run_check(file)
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert run_check(tmp_path / "missing.json").returncode == 1


@pytest.mark.parametrize(
    "pages",
    [[(1, 0, 4), (1, 5, 8)], [(2, 0, 4), (1, 5, 8)], [(1, 5, 8), (2, 0, 4)]],
    ids=["one number twice", "numbers out of order", "offsets out of order"],
)
def test_pages_follow_one_another(pages: list[tuple[int, int, int]]) -> None:
    request = {
        "schema_version": "1",
        "environment": "simulated",
        "event_id": "00000000-0000-0000-0000-000000000001",
        "event_revision": 1,
        "text": "abcd\fefg",
        "text_sha256": hashlib.sha256(b"abcd\fefg").hexdigest(),
        "pages": [{"page": page, "start": start, "end": end} for page, start, end in pages],
    }
    with pytest.raises(ValueError, match="pages must follow one another"):
        agents.DocumentRequest.model_validate_json(json.dumps(request))
