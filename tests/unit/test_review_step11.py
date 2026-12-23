from cybertrace_contracts.text_rules import check_shape

from cybertrace.domains.intelligence.normalize import normalize


def test_ipv6_url_accepted_by_contract_normalizes_as_a_url() -> None:
    value = "https://[2001:db8::1]/offer"
    check_shape("url", value)
    assert normalize("url", value) == (value, True)
