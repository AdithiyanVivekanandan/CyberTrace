import pytest

from cybertrace.domains.auth.service import address_group


@pytest.mark.parametrize(
    ("host", "group"),
    [
        ("192.0.2.7", "192.0.2.7"),
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("::ffff:192.0.2.7", "192.0.2.7"),
        ("", "unknown"),
        ("x" * 500, "unknown"),
    ],
)
def test_login_limits_group_addresses_by_who_controls_them(host: str, group: str) -> None:
    assert address_group(host) == group
