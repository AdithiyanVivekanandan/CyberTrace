import time

import pytest
from cybertrace_contracts.text_rules import SHAPES, check_shape


@pytest.mark.parametrize(
    ("obs_type", "value"),
    [
        ("phone", "+91 (98765) 43-210"),
        ("phone", "\uff19\uff18\uff17\uff16\uff15\uff14\uff13\uff12\uff11\uff10"),
        ("phone", "98765 4321O"),
        ("bank_account", "SBI 0001 2345 678"),
        ("email", "ரவி@example.com"),
        ("upi_id", "demo.seller@examplebank"),
        ("url", "https://shop.example/offer?id=1"),
        ("url", "shop.example"),
        ("url", "shop.example:8080/offer?mail=a@b.example"),
        ("url", "http://192.0.2.7/"),
        ("url", "http://[2001:db8::1]:8080"),
        ("url", "https://user@shop.example/x"),
        ("url", "https://தமிழ்.example/சலுகை"),
        ("domain", "தமிழ்.example"),
        ("profile_url", "t.me/demo_seller"),
        ("profile_url", "social.example/@demo"),
        ("profile_url", "https://social.example/@demo"),
        ("domain", "shop.example"),
        ("handle", "@demo_seller"),
        ("telegram_id", "123456789"),
        ("whatsapp_id", "919876543210@s.whatsapp.net"),
        ("crypto_address", "0x52908400098527886E0F7030069857D2E4169EE7"),
        ("name", "anything 1@2"),
    ],
)
def test_plausible_values_pass_even_if_badly_written(obs_type: str, value: str) -> None:
    check_shape(obs_type, value)


@pytest.mark.parametrize(
    ("obs_type", "value"),
    [
        ("phone", "ravi@example.com"),
        ("phone", "Ravi"),
        ("bank_account", "demo.seller@examplebank"),
        ("email", "98765 43210"),
        ("email", "ravi at example"),
        ("upi_id", "98765 43210"),
        ("url", "ravi@example.com"),
        ("url", "ravi.k@example.com/x"),
        ("url", "https://"),
        ("url", "https:///offer"),
        ("url", "https://[2001:db8::1/offer"),
        ("url", "https://a@b@c.example"),
        ("url", "javascript://shop.example"),
        ("url", "3.5 lakh"),
        ("domain", "ravi.k@example.com"),
        ("domain", "shop..example"),
        ("profile_url", "@demo_seller"),
        ("domain", "https://shop.example/offer"),
        ("handle", "ravi@example.com"),
        ("telegram_id", "two words"),
        ("whatsapp_id", "ravi@example.com"),
        ("crypto_address", "98765 43210"),
    ],
)
def test_values_of_another_type_are_refused(obs_type: str, value: str) -> None:
    with pytest.raises(ValueError, match="cannot be of that type"):
        check_shape(obs_type, value)


@pytest.mark.parametrize("piece", ["1", "a", ".", "@", "a.", "1 ", "a@", "https://", "[:"])
@pytest.mark.parametrize("end", ["@", " ", "\n"])
def test_long_hostile_values_are_checked_quickly(piece: str, end: str) -> None:
    """Values come from untrusted text, so no pattern may take explosive time."""
    value = (piece * 2_000)[:1_999] + end
    started = time.process_time()
    for shape in SHAPES.values():
        shape.fullmatch(value)
    assert time.process_time() - started < 1
