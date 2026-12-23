"""Rule-based stand-ins for the members' agents, until theirs are plugged in.

They have the signature theirs will have. Every value they report is copied exactly from the text,
and its offsets count code points. Where rules cannot do the work, they claim nothing.
"""

import re
from typing import Literal

from cybertrace_contracts.agents import (
    Assessment,
    CollectionRequest,
    CommunicationRequest,
    CommunicationResult,
    DocumentMention,
    DocumentRequest,
    DocumentResult,
    ExtractionRequest,
    IntelligenceRequest,
    IntelligenceResult,
    Mention,
    MentionsResult,
    NavigatorRequest,
    NavigatorResult,
    Pattern,
    ProfilingRequest,
    ProfilingResult,
)
from cybertrace_contracts.names import ClaimType, ObservationType, Polarity, SpeakerRole
from cybertrace_contracts.text_rules import TOP_LEVEL

from cybertrace.agents.port import AgentModel

# In this order: a value found by an earlier pattern is not reported again by a later one.
# A group named "value" marks the value; without it the whole match is the value.
VALUES: list[tuple[ObservationType, re.Pattern[str]]] = [
    ("url", re.compile(r"(?:https?://|www\.)[^\s<>\"']*[^\s<>\"'.,;:!?)\]]", re.IGNORECASE)),
    ("email", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.ASCII)),
    ("upi_id", re.compile(r"(?<![\w.+-])[\w.-]{2,}@[a-z][a-z0-9]+(?![\w@-]|\.\w)", re.I | re.A)),
    (
        "crypto_address",
        re.compile(
            r"\b(?:0x[0-9a-fA-F]{40}|bc1[0-9a-z]{25,60}|T[1-9A-HJ-NP-Za-km-z]{33}"
            r"|[13][1-9A-HJ-NP-Za-km-z]{25,34})\b"
        ),
    ),
    (
        "bank_account",
        re.compile(
            r"(?:a/c|\bacc(?:ount)?\b|\bacct\b|கணக்கு)[^\d\n]{0,20}(?<!\d)(?P<value>\d{9,18})(?!\d)",
            re.IGNORECASE,
        ),
    ),
    (
        "phone",
        re.compile(
            r"(?<![\w+])(?:(?:\+?91|0)[ -]?)?[6-9]\d{4}[ -]?\d{5}(?!\w)"
            r"|(?<![\w+])\+\d{1,3}[ -]?\d{6,12}(?!\w)",
            re.ASCII,
        ),
    ),
    ("handle", re.compile(r"(?<![\w@.])@[A-Za-z]\w{3,31}\b", re.ASCII)),
    (
        "domain",
        re.compile(rf"(?<![\w@.-])(?:[a-z0-9-]+\.)+(?:{TOP_LEVEL})\b", re.IGNORECASE),
    ),
]
# Checked in this order against the clause that holds the value.
CUES: list[tuple[Polarity, re.Pattern[str]]] = [
    (
        "example",
        re.compile(r"\bexample\b|\be\.g\b|\bsample\b|\budharanam|உதாரண", re.IGNORECASE),
    ),
    (
        "negated",
        re.compile(
            r"\bnot\b|\bnever\b|n[o']t\b|\bdont\b|\bwrong\b|\billai?\b|\bkidaiya|இல்லை|அல்ல|தவறான",
            re.IGNORECASE,
        ),
    ),
    (
        "hypothetical",
        re.compile(r"\bif\b|\bsuppose\b|\bwould\b|\boru ?vela|ஒருவேளை", re.IGNORECASE),
    ),
]
QUOTED = re.compile(
    r"\b(?:he|she|they|friend|agent) (?:said|sent|says|told)\b"
    r"|\bforwarded\b|^\s*>|\bsonnanga\b|சொன்னார்",
    re.IGNORECASE,
)
# The comma of "for example," does not end its clause.
CLAUSE_END = re.compile(r"(?:[.!?;]|(?<!example),)(?:\s|$)|\n")


def clause(text: str, start: int, end: int) -> str:
    """The words around the value, up to the punctuation on both sides. The value is left out,
    so that nothing inside it can label it.
    """
    before = [found.end() for found in CLAUSE_END.finditer(text, 0, start)]
    after = CLAUSE_END.search(text, end)
    words_before = text[before[-1] if before else 0 : start]
    return f"{words_before} {text[end : after.start() if after else len(text)]}"


def find(text: str, speaker: SpeakerRole) -> list[Mention]:
    taken: list[tuple[int, int]] = []
    found = []
    for obs_type, pattern in VALUES:
        group = "value" if "value" in pattern.groupindex else 0
        for match in pattern.finditer(text):
            start, end = match.span(group)
            if any(start < other_end and other_start < end for other_start, other_end in taken):
                continue
            taken.append((start, end))
            around = clause(text, start, end)
            observed = obs_type in ("url", "domain")
            claim: ClaimType = "observed" if observed else "claimed"
            found.append(
                Mention(
                    obs_type=obs_type,
                    raw_value=text[start:end],
                    start=start,
                    end=end,
                    claim_type=claim,
                    polarity=next((p for p, cue in CUES if cue.search(around)), "affirmed"),
                    speaker_role="quoted_third_party" if QUOTED.search(around) else speaker,
                )
            )
    return sorted(found, key=lambda mention: mention.start)


def extract(request: ExtractionRequest, model: AgentModel) -> MentionsResult:
    return MentionsResult(
        schema_version="1", mentions=find(request.text, request.speaker_role)[:500]
    )


def analyse_document(request: DocumentRequest, model: AgentModel) -> DocumentResult:
    mentions = []
    for mention in find(request.text, "unknown"):
        pages = [p.page for p in request.pages if p.start <= mention.start < mention.end <= p.end]
        if pages:
            mentions.append(DocumentMention(**mention.model_dump(), page=pages[0]))
    return DocumentResult(schema_version="1", mentions=mentions[:2_000])


PatternName = Literal[
    "urgency",
    "payment_request",
    "credential_request",
    "guaranteed_returns",
    "impersonation_claim",
    "move_to_other_platform",
]
BEHAVIOUR_WORDS: list[tuple[PatternName, str, str]] = [
    (
        "urgency",
        "A message presses for quick action.",
        r"\burgent|\bimmediately\b|\btoday only\b|\bseekiram|உடனே|அவசரம்",
    ),
    (
        "payment_request",
        "A message asks for money.",
        r"\b(?:send|pay|transfer|deposit)\b.{0,30}(?:money|amount|fee|rs\b|₹|rupees)|பணம் அனுப்",
    ),
    (
        "credential_request",
        "A message asks for a secret code.",
        r"\botp\b|\bpassword\b|\b(?:upi|atm) pin\b|கடவுச்சொல்|ஓடிபி",
    ),
    (
        "guaranteed_returns",
        "A message promises a sure profit.",
        r"\bguarantee|\bdouble your\b|\b100% (?:profit|return)",
    ),
    (
        "impersonation_claim",
        "A message says the sender speaks for an institution.",
        r"\b(?:i am|this is|we are) (?:from|calling from) .{0,40}(?:bank|police|customer care)",
    ),
    (
        "move_to_other_platform",
        "A message asks to move to another app.",
        r"\b(?:join|message|add|come to)\b.{0,30}\b(?:telegram|whatsapp)\b",
    ),
]
BEHAVIOUR = [
    (name, explanation, re.compile(words, re.IGNORECASE))
    for name, explanation, words in BEHAVIOUR_WORDS
]


def analyse(request: CommunicationRequest, model: AgentModel) -> CommunicationResult:
    patterns = []
    for name, explanation, pattern in BEHAVIOUR:
        cited = [
            turn.event_id
            for turn in request.turns
            if turn.speaker_role == "participant" and pattern.search(turn.text)
        ]
        if cited:
            patterns.append(
                Pattern(pattern=name, explanation=explanation, source_turn_ids=cited[:200])
            )
    return CommunicationResult(schema_version="1", patterns=patterns)


def collect(request: CollectionRequest, model: AgentModel) -> MentionsResult:
    return MentionsResult(schema_version="1", mentions=find(request.text, "unknown")[:500])


def correlate(request: IntelligenceRequest, model: AgentModel) -> IntelligenceResult:
    """A relation needs judgement. The exact matches are the backend's own work."""
    return IntelligenceResult(schema_version="1", relations=[])


def profile(request: ProfilingRequest, model: AgentModel) -> ProfilingResult:
    assessment = Assessment(
        category="undetermined", rationale="No profiling agent is plugged in.", observation_ids=[]
    )
    return ProfilingResult(
        schema_version="1", assessment=assessment, assertions=[], open_questions=[]
    )


def navigate(request: NavigatorRequest, model: AgentModel) -> NavigatorResult:
    """Never touches a page: a person takes over."""
    return NavigatorResult(
        schema_version="1", action="escalate", element_ref=None, reason_code="NO_NAVIGATOR"
    )
