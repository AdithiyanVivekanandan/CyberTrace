"""One written form per value, so that the same value is recognised again.

A value that does not normalize is kept for review and is never matched exactly.
"""

import re
from collections.abc import Callable
from ipaddress import ip_address
from urllib.parse import urlsplit, urlunsplit

from cybertrace_contracts.names import ObservationType
from cybertrace_contracts.text_rules import visible

NORMALIZER_VERSION = "2"
Rule = Callable[[str], str | None]


def matching(pattern: str, value: str) -> str | None:
    return value if re.fullmatch(pattern, value) else None


def phone(value: str) -> str | None:
    """International form. Ten digits that start like an Indian mobile number get +91."""
    digits = re.sub(r"\D", "", value)
    if value.startswith("+"):
        return matching(r"\+\d{8,15}", "+" + digits)
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 12 and digits.startswith("91"):
        return "+" + digits
    return "+91" + digits if re.fullmatch(r"[6-9]\d{9}", digits) else None


def url(value: str) -> str | None:
    """Host in lower case, no default port, no fragment. The path keeps its case."""
    try:
        parts = urlsplit(value if "://" in value else "https://" + value)
        host, port = parts.hostname or "", parts.port
        if ":" in host:  # IPv6, which urlsplit returns without its brackets.
            host = f"[{ip_address(host).compressed}]"
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not ("." in host or host.startswith("[")):
        return None
    if port and port != {"http": 80, "https": 443}[scheme]:
        host = f"{host}:{port}"
    return urlunsplit((scheme, host, parts.path.rstrip("/"), parts.query, ""))


def domain(value: str) -> str | None:
    name = value.lower().rstrip(".").removeprefix("www.")
    return matching(r"(?:[^\s./?#@:]+\.)+[^\s./?#@:]{2,}", name)


def crypto(value: str) -> str | None:
    """Ethereum and bech32 ignore case. Base58 addresses do not."""
    if re.fullmatch(r"0x[0-9a-fA-F]{40}|(?i:bc1[0-9a-z]{25,60})", value):
        return value.lower()
    return matching(r"[1-9A-HJ-NP-Za-km-z]{26,44}", value)


def handle(value: str) -> str | None:
    return matching(r"[a-z0-9_.]{3,64}", value.removeprefix("@").lower())


RULES: dict[ObservationType, Rule] = {
    "phone": phone,
    "whatsapp_id": lambda value: phone(value.split("@")[0]),
    "email": lambda value: matching(r"[^\s@]+@[^\s@.]+(\.[^\s@.]+)+", value.lower()),
    "upi_id": lambda value: matching(r"[a-z0-9._-]{2,256}@[a-z][a-z0-9]{1,63}", value.lower()),
    "url": url,
    "profile_url": url,
    "domain": domain,
    "crypto_address": crypto,
    "bank_account": lambda value: matching(r"\d{9,18}", re.sub(r"[ -]", "", value)),
    "handle": handle,
    "telegram_id": handle,
}


def normalize(obs_type: ObservationType, raw_value: str) -> tuple[str | None, bool | None]:
    """The normalized value and whether its format is valid. Both are None without a rule."""
    rule = RULES.get(obs_type)
    if rule is None:
        return None, None
    value = rule(visible(raw_value).strip())
    return value, value is not None
