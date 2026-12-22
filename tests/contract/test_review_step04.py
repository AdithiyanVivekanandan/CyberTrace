import json
from pathlib import Path

import pytest
from cybertrace_contracts.agents import ExtractionExchange
from cybertrace_contracts.base import check_span
from cybertrace_contracts.text_rules import check_shape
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


@pytest.mark.parametrize("label", ["url", "profile_url"])
def test_dotted_email_cannot_be_a_web_address(label: str) -> None:

    with pytest.raises(ValueError, match="cannot be of that type"):
        check_shape(label, "ravi.k@example.com")


def test_url_accepts_an_ipv6_host() -> None:
    check_shape("url", "https://[2001:db8::1]/offer")
