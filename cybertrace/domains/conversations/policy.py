"""Who decides whether a proposal may be sent. Plain code, with its reasons recorded."""

from collections.abc import Sequence
from dataclasses import dataclass

from cybertrace_contracts.names import ProposalAction

from cybertrace.agents import safety

POLICY_VERSION = "1"


@dataclass(frozen=True)
class Verdict:
    status: str  # ALLOWED, NEEDS_REVIEW or BLOCKED
    reasons: list[str]


def missing_actions(needed: Sequence[str], allowed: Sequence[str]) -> list[str]:
    return [f"NOT_ALLOWED_{action.upper()}" for action in needed if action not in allowed]


def needed_actions(draft: str) -> list[str]:
    """What an engagement must allow for this reply to be sent without a person."""
    return ["auto_reply", "ask_questions"] if "?" in draft else ["auto_reply"]


def assess(
    action: ProposalAction,
    draft: str | None,
    allowed: Sequence[str],
    earlier: str = "",
    incoming: str = "",
) -> Verdict:
    """An unsafe draft is blocked. A human decides whatever the engagement did not approve, and
    whatever follows a message that shows distress or asks us to stop.
    """
    if draft is not None and (unsafe := safety.problems(draft, earlier)):
        return Verdict("BLOCKED", unsafe)
    if held := safety.concerns(incoming):
        return Verdict("NEEDS_REVIEW", held)
    if action in ("escalate", "propose_close"):
        return Verdict("NEEDS_REVIEW", [action.upper()])
    if draft is None:
        return Verdict("ALLOWED", [])
    if missing := missing_actions(needed_actions(draft), allowed):
        return Verdict("NEEDS_REVIEW", missing)
    return Verdict("ALLOWED", [])
