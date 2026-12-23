"""Phrase checks on free text. They catch plain mistakes; they are not the full safety filter."""

import re
import unicodedata

TOP_LEVEL = "com|in|org|net|info|biz|io|me|ly|app|xyz|shop|store|site|online|top|link"
LINK = re.compile(r"https?:|www\.|\b[\w-]+\.(?:" + TOP_LEVEL + r")\b")
RECIPIENT = re.compile(r"\S@\w|(?<!\w)@\w{3,}|\d(?:[ ().+-]*\d){6,}")
CREDENTIAL = re.compile(
    r"\b(?:pass ?(?:word|code|phrase)|otp|cvv|pin(?! ?code)|private key|seed phrase)\b"
    r"|கடவுச்சொல்|ஓடிபி|ரகசிய எண்"
)
IDENTITY = re.compile(
    r"\bsame (?:person|individual|man|woman|owner|operator)\b"
    r"|\b(?:is|are|was) (?:owned|operated|controlled|run) by\b"
    r"|\bis the (?:real )?(?:owner|holder|operator|person)\b"
    r"|\bbelongs? to\b|\b(?:real|true) (?:identity|name)\b|ஒரே நபர்|உரிமையாளர்"
)

NUMBER = re.compile(r"(?:[^\d@]*\d){6}[^@]*")  # Six digits or more, and no @.
ADDRESS = re.compile(r"[^\s@]+@[^\s@]+")
HOST = r"[^\s./?#@:\[\]]+(?:\.[^\s./?#@:\[\]]+)+"
# A web address has a scheme and a host, or is a bare host name. Only the first may hold a user
# name before the host, so an email address is never a web address. An @ later in it is fine.
WEB = re.compile(
    r"(?:https?://(?:[^\s/?#@]*@)?(?:\[[0-9a-f:.]+\]|[^\s/?#@:\[\]]+)|" + HOST + r")"
    r"(?::\d+)?(?:[/?#]\S*)?"
)
# The loosest shape of each type. It refuses a wrong label, not a badly written value: step 11
# normalizes values, and keeps those it cannot normalize for review.
SHAPES = {
    "phone": NUMBER,
    "bank_account": NUMBER,
    "email": ADDRESS,
    "upi_id": ADDRESS,
    "url": WEB,
    "profile_url": WEB,
    "domain": re.compile(HOST),
    "handle": re.compile(r"@?[^\s@]+"),
    "telegram_id": re.compile(r"@?[^\s@]+"),
    "whatsapp_id": re.compile(r"\+?\d[\d ()-]{5,}(?:@\S+)?"),
    "crypto_address": re.compile(r"[a-z0-9:]{20,}"),
}


def visible(text: str) -> str:
    """Undo lookalike widths and drop invisible characters. The case of letters stays."""
    seen = (char for char in text if unicodedata.category(char) != "Cf")
    return unicodedata.normalize("NFKC", "".join(seen))


def plain(text: str) -> str:
    """The text as it is compared when looking for phrases."""
    return visible(text).lower()


def safe_draft(text: str) -> str:
    found = plain(text)
    if LINK.search(found):
        raise ValueError("a draft cannot contain a link")
    if RECIPIENT.search(found):
        raise ValueError("a draft cannot contain a contact or account number")
    if CREDENTIAL.search(found):
        raise ValueError("a draft cannot mention a password, OTP or PIN")
    return text


def no_identity_claim(text: str) -> str:
    """A shared phone, UPI ID or handle is a lead. It never says who someone is."""
    if IDENTITY.search(plain(text)):
        raise ValueError("a finding cannot claim ownership or identity")
    return text


def check_shape(obs_type: str, value: str) -> None:
    shape = SHAPES.get(obs_type)
    if shape and not shape.fullmatch(plain(value)):
        raise ValueError("the value cannot be of that type")
