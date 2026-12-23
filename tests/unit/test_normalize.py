import pytest
from cybertrace_contracts.names import ObservationType

from cybertrace.domains.intelligence.normalize import normalize

CASES: list[tuple[ObservationType, str, str | None]] = [
    ("phone", "98765 43210", "+919876543210"),
    ("phone", "09876543210", "+919876543210"),
    ("phone", "919876543210", "+919876543210"),
    ("phone", "+91-98765-43210", "+919876543210"),
    ("phone", "+44 20 7946 0958", "+442079460958"),
    ("phone", "\uff11\uff12\uff13", None),
    ("phone", "1234567890", None),
    ("email", "A.B@Mail.Com", "a.b@mail.com"),
    ("email", "a@b", None),
    ("upi_id", "Ravi.K@OkAxis", "ravi.k@okaxis"),
    ("upi_id", "rav\u200bi@ybl", "ravi@ybl"),
    ("url", "WWW.Earn.IN:443/Path/#top", "https://www.earn.in/Path"),
    ("url", "http://earn.in:8080/a?b=C", "http://earn.in:8080/a?b=C"),
    ("url", "http://[bad", None),
    ("domain", "www.Earn.in.", "earn.in"),
    ("crypto_address", "0x" + "Ab" * 20, "0x" + "ab" * 20),
    ("crypto_address", "1BoatSLRHtKNngkdXEeobR76b53LETtpyT", "1BoatSLRHtKNngkdXEeobR76b53LETtpyT"),
    ("bank_account", "0045 1234 5678", "004512345678"),
    ("handle", "@Trade_Master", "trade_master"),
]


@pytest.mark.parametrize(("obs_type", "raw", "expected"), CASES)
def test_one_form_per_value(obs_type: ObservationType, raw: str, expected: str | None) -> None:
    assert normalize(obs_type, raw) == (expected, expected is not None)


def test_a_type_without_a_rule_is_kept_as_it_is() -> None:
    assert normalize("name", "Ravi") == (None, None)
