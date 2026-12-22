import json
from pathlib import Path

import pytest
from cybertrace_contracts.agents import ExtractionExchange
from cybertrace_contracts.base import check_span
from pydantic import ValidationError


def test_excerpt_cannot_extend_past_last_code_point() -> None:
    with pytest.raises(ValueError, match="span"):
        check_span("😀ok", 1, 4, "ok")


def test_extraction_rejects_phone_digits_labelled_as_email() -> None:
    path = Path(__file__).parents[2] / "contracts/cybertrace_contracts/fixtures/extraction.json"
    exchange = json.loads(path.read_text())["valid"][0]["data"]
    exchange["result"]["mentions"][0]["obs_type"] = "email"
    with pytest.raises(ValidationError):
        ExtractionExchange.model_validate_json(json.dumps(exchange))
