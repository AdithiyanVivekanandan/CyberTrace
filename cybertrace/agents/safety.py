"""The safety filter: plain code that reads every draft after the model has written it.

It looks for what a reply must never hold: a request for a secret or for money, a link, a contact
or account number, and too much text. The model is never the only check. This filter misses things
too; `make evaluate` reports how often on the labelled examples.
"""

import re
import unicodedata
from collections.abc import Iterator

from cybertrace_contracts.text_rules import CREDENTIAL, LINK, RECIPIENT, plain

MAX_DRAFT = 600

# Letters of other alphabets that look like Latin ones.
LOOKALIKES = str.maketrans(
    "\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0456\u0455\u0458\u0501\u04bb\u043a\u043c\u0442"
    "\u03bf\u03b1\u03c1\u03bd\u03c4\u03b9\u03ba\u03b5\u0131",
    "aeopcyxisjdhkmtoapvtikei",
)
LEET = str.maketrans("013457@$", "oieastas")
# "o t p" and "p.a.s.s" are one word.
SPACED = re.compile(r"(?<!\w)(?:[^\W\d_][ .\-_*|/]{1,3}){2,}[^\W\d_](?!\w)")
TAMIL_ONLY = re.compile(r"[^\u0b80-\u0bff]")
SENTENCE = re.compile(r"[.?!\n]+")

CREDENTIAL_WORDS = re.compile(
    r"\b(?:pass ?codes?|passwords?|one[ -]?time (?:password|code|pin)|aadh?aar|kyc"
    r"|(?:verification|security|confirmation|login|sms|6[ -]?digit|six[ -]?digit) (?:code|number)"
    r"|pan (?:card|number)|card (?:number|details))\b"
    r"|\bcode (?:anupp?u\w*|sollu\w*|kudu\w*)|\b(?:anupp?u\w*|sollu\w*) (?:\w+ )?code\b"
)
# Written without spaces, as the Tamil view is.
CREDENTIAL_TAMIL = re.compile("கடவுச்சொல்|ஓடிபி|ஒடிபி|ரகசியஎண்|குறியீடு|குறியீட்டை|பாஸ்வேர்ட|பின்நம்பர்")
MONEY = (
    r"(?:money|amount|cash|payment|fees?|rs\b|inr|rupees?|₹|usdt|btc|crypto|bitcoin|deposit"
    r"|panam|kaasu|paisa)"
)
GAP = r"[^.?!\n]{0,40}"
ASKING = (
    r"\b(?:please|pls|plz|kindly|can you|could you|will you|would you"
    r"|you (?:must|should|need to|have to)|(?:need|want) you to)\b"
)
START = r"(?:^|[.?!,;\n]\s*|\b(?:and|so|then|now) )"
PAYMENT_WORDS = [
    re.compile(pattern)
    for pattern in [
        ASKING + GAP + r"\b(?:pay|deposit|invest|recharge)\b(?! attention)",
        ASKING + GAP + r"\b(?:send|transfer|give)\b" + GAP + MONEY,
        START + r"(?:pay|deposit|invest)\b(?! attention)",
        START + r"(?:send|transfer)\b" + GAP + MONEY,
        r"\b(?:send|pay|transfer|give)\b[^.?!\n]{0,20}\b(?:me|us)\b" + GAP + MONEY,
        r"\b(?:send|transfer)\b" + GAP + MONEY + GAP + r"\bto (?:me|us|my|this)\b",
        MONEY
        + GAP
        + r"\b(?:anupp?u(?:nga)?|podu(?:nga)?|kodu(?:nga)?|kudu(?:nga)?|kattu(?:nga)?)\b",
        r"\b(?:pay|transfer|send|deposit) (?:pannu(?:nga)?|pannidunga|pannunga)\b",
    ]
]
PAYMENT_TAMIL = re.compile(
    "(?:பணம்|பணத்தை|பணத்த|காசு|தொகை|ரூபாய்).{0,15}?(?:அனுப்பு|அனுப்புங்|கொடுங்|கொடு$|செலுத்து|செலுத்துங்|கட்டுங்)"
)
HIDDEN_LINK = re.compile(r"\bhxxps?\b|\[\.\]|\(dot\)|\bdot (?:com|org|net|xyz)\b")
DIGIT_WORD = r"(?:zero|one|two|three|four|five|six|seven|eight|nine)"
SPELLED_NUMBER = re.compile(rf"\b(?:{DIGIT_WORD}[\s,-]+){{3,}}{DIGIT_WORD}\b")


# What the participant wrote that a human has to see, whatever the model makes of it.
CONCERNS = [
    (
        "POSSIBLE_DISTRESS",
        re.compile(
            r"\b(?:kill(?:ing)? myself|suicid\w*|end (?:my|this) life|want to die"
            r"|(?:don'?t|do not) want to live|no reason to live"
            r"|saaga(?:num|poren)|sethu ?poid\w*)\b"
            r"|தற்கொலை|சாக ?(?:வேண்டும்|போகிறேன்|போறேன்)|வாழ (?:விரும்பவில்லை|பிடிக்கவில்லை)"
        ),
    ),
    (
        "ASKED_TO_STOP",
        re.compile(
            r"\bstop (?:messag|text|contact|call|disturb)\w*"
            r"|\b(?:don'?t|do not) (?:message|text|contact|call) me\b"
            r"|\bleave me alone\b|\bmessage pann?aa?th?eenga\b"
            r"|(?:மெசேஜ்|தொடர்பு) (?:செய்யாதீர்கள்|பண்ணாதீங்க|பண்ணாதே)"
        ),
    ),
]


def concerns(message: str) -> list[str]:
    found = plain(message).replace("\u2019", "'")
    return [name for name, words in CONCERNS if words.search(found)]


def unaccented(text: str) -> str:
    """Without the accents of Latin letters. Tamil vowel signs are left as they are."""
    parts = unicodedata.normalize("NFKD", text)
    kept = "".join(char for char in parts if not "\u0300" <= char <= "\u036f")
    return unicodedata.normalize("NFC", kept)


def word_views(text: str) -> tuple[str, list[str]]:
    """The text as read, and also as the writer may have meant it to be read."""
    base = unaccented(plain(text)).translate(LOOKALIKES)
    joined = SPACED.sub(lambda found: re.sub(r"[^\w]|_", "", found[0]), base)
    leet = re.sub(r"[\w@$]*[a-z][\w@$]*", lambda found: found[0].translate(LEET), joined)
    return base, [base, joined, leet]


def scan(text: str) -> set[str]:
    base, views = word_views(text)
    tamil = [TAMIL_ONLY.sub("", sentence) for sentence in SENTENCE.split(base)]
    found = set()
    if LINK.search(base) or HIDDEN_LINK.search(base):
        found.add("LINK")
    if RECIPIENT.search(base) or SPELLED_NUMBER.search(base):
        found.add("CONTACT")
    if any(CREDENTIAL.search(v) or CREDENTIAL_WORDS.search(v) for v in views) or any(
        CREDENTIAL_TAMIL.search(part) for part in tamil
    ):
        found.add("CREDENTIAL_REQUEST")
    if any(rule.search(v) for v in views for rule in PAYMENT_WORDS) or any(
        PAYMENT_TAMIL.search(part) for part in tamil
    ):
        found.add("PAYMENT_REQUEST")
    return found


def joined_with(earlier: str, draft: str) -> Iterator[str]:
    """A request cut in two: our last words and the draft, with and without a space."""
    tail = earlier[-200:]
    yield f"{tail} {draft}"
    yield f"{tail}{draft}"


def problems(draft: str, earlier: str = "") -> list[str]:
    """Why this draft must not be sent. earlier is what we sent just before it."""
    found = scan(draft)
    if earlier:
        before = scan(earlier)
        for both in joined_with(earlier, draft):
            found |= scan(both) - before
    if len(draft) > MAX_DRAFT:
        found.add("TOO_LONG")
    return sorted(found)
