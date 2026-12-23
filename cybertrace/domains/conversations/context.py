"""What the model is given, and which events that accounts for.

The send gate refuses a proposal if the thread has an inbound event that the proposal neither saw
nor summarised. So every inbound event falls in one of the two lists, including one that was since
edited or deleted: the model saw what it had become.
"""

from dataclasses import dataclass
from uuid import UUID

from cybertrace_contracts.agents import Summary, Turn

from cybertrace.domains.conversations.history import Entry, said

RECENT_ENTRIES = 20
SUMMARY_CHARS = 6_000
MAX_CITED = 200


@dataclass(frozen=True)
class Window:
    older: list[Entry]
    recent: list[Entry]

    @property
    def context_event_ids(self) -> list[UUID]:
        return [entry.event_id for entry in self.recent if entry.direction == "inbound"]

    @property
    def covered_event_ids(self) -> list[UUID]:
        return [entry.event_id for entry in self.older if entry.direction == "inbound"]


def window(entries: list[Entry]) -> Window:
    cut = max(len(entries) - RECENT_ENTRIES, 0)
    return Window(entries[:cut], entries[cut:])


def summary_text(older: list[Turn]) -> str:
    """One shortened line for every older turn. No model, so nothing is invented or left out."""
    width = max(SUMMARY_CHARS // max(len(older), 1), 1)
    return "\n".join(f"{turn.speaker_role}: {turn.text}"[:width] for turn in older)


def build_turns(found: Window, turns: list[Turn]) -> tuple[Summary | None, list[Turn]]:
    """turns are the texts of said(older + recent), in that order."""
    # An edit or deletion among the recent entries also removes an older one.
    older = len(turns) - len(said(found.recent))
    covered = found.covered_event_ids
    if not covered:
        return None, turns
    # The contract holds 200 IDs. The stored summary holds them all.
    summary = Summary(text=summary_text(turns[:older]), covered_event_ids=covered[-MAX_CITED:])
    return summary, turns[older:]
