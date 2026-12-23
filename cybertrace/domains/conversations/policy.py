"""Who decides whether a proposal may be sent. Plain code, with its reasons recorded."""

from collections.abc import Sequence
from dataclasses import dataclass

from cybertrace_contracts.names import ProposalAction

from cybertrace.agents import safety

POLICY_VERSION = "2"
# No draft goes out by itself until an independent set of hostile drafts passes: the filter missed
# all 15 reworded requests that it was never tuned on.
AUTO_SEND = False
# A question cannot be told by its punctuation, so any reply may be one.
REPLY_ACTIONS = ("auto_reply", "ask_questions")


@dataclass(frozen=True)
class Verdict:
    status: str  # ALLOWED, NEEDS_REVIEW or BLOCKED
    reasons: list[str]


def held_for_person(allowed: Sequence[str]) -> list[str]:
    """Why a draft may not be sent without a person. Empty if it may."""
    if missing := [f"NOT_ALLOWED_{a.upper()}" for a in REPLY_ACTIONS if a not in allowed]:
        return missing
    return [] if AUTO_SEND else ["AUTO_SEND_OFF"]


def assess(
    action: ProposalAction,
    draft: str | None,
    allowed: Sequence[str],
    earlier: str = "",
    incoming: str = "",
) -> Verdict:
    """An unsafe draft is blocked. A human decides whatever may not be sent by itself, and
    whatever follows a message that shows distress or asks us to stop.
    """
    if draft is not None and (unsafe := safety.problems(draft, earlier)):
        return Verdict("BLOCKED", unsafe)
    if held := safety.concerns(incoming):
        return Verdict("NEEDS_REVIEW", held)
    if action in ("escalate", "propose_close"):
        return Verdict("NEEDS_REVIEW", [action.upper()])
    if draft is not None and (held := held_for_person(allowed)):
        return Verdict("NEEDS_REVIEW", held)
    return Verdict("ALLOWED", [])
