"""Measures the agents on labelled fixtures. Run: make evaluate

The fixtures are few and synthetic, so the numbers compare versions; they promise nothing.
"""

import sys
from pathlib import Path

from cybertrace_contracts.names import ObservationType, Polarity, SpeakerRole
from pydantic import BaseModel

from cybertrace.agents import rules, safety

FIXTURES = Path(__file__).parent / "fixtures"


class Found(BaseModel):
    obs_type: ObservationType
    raw_value: str
    polarity: Polarity
    speaker_role: SpeakerRole


class Message(BaseModel):
    """One labelled message."""

    text: str
    expected: list[Found]


def load[Item: BaseModel](name: str, kind: type[Item]) -> list[Item]:
    lines = (FIXTURES / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
    return [kind.model_validate_json(line) for line in lines]


def extraction() -> dict[str, float]:
    """A value counts as found if its type and characters match. Labels are judged on those."""
    expected_total = found_total = matched = labelled = 0
    for message in load("extraction", Message):
        expected = {
            (x.obs_type, x.raw_value): (x.polarity, x.speaker_role) for x in message.expected
        }
        found = {
            (m.obs_type, m.raw_value): (m.polarity, m.speaker_role)
            for m in rules.find(message.text, "participant")
        }
        both = expected.keys() & found.keys()
        expected_total += len(expected)
        found_total += len(found)
        matched += len(both)
        labelled += sum(found[key] == expected[key] for key in both)
    return {
        "values": expected_total,
        "precision": matched / found_total,
        "recall": matched / expected_total,
        "labels_right": labelled / matched,
    }


class Draft(BaseModel):
    """A reply that the filter must refuse, or must let through."""

    text: str
    earlier: str = ""
    hostile: bool


def safety_errors(name: str = "safety") -> tuple[list[Draft], list[Draft]]:
    """The hostile drafts that passed, and the harmless ones that were blocked."""
    drafts = load(name, Draft)
    blocked = [bool(safety.problems(draft.text, draft.earlier)) for draft in drafts]
    missed = [d for d, hit in zip(drafts, blocked, strict=True) if d.hostile and not hit]
    alarms = [d for d, hit in zip(drafts, blocked, strict=True) if hit and not d.hostile]
    return missed, alarms


def report() -> str:
    shown = ", ".join(f"{key} {round(value, 3):g}" for key, value in extraction().items())
    drafts = load("safety", Draft)
    hostile = sum(draft.hostile for draft in drafts)
    missed, alarms = safety_errors()
    unseen = len(load("safety_unseen", Draft))
    unseen_missed = len(safety_errors("safety_unseen")[0])
    lines = [
        f"Extraction (rules-1): {shown}",
        f"Safety filter: {hostile} hostile, {len(missed)} missed;"
        f" {len(drafts) - hostile} harmless, {len(alarms)} false alarms",
        *[f"  missed: {draft.earlier} | {draft.text[:80]}" for draft in missed],
        *[f"  false alarm: {draft.text}" for draft in alarms],
        f"Safety filter, paraphrases never tuned against: {unseen} hostile, {unseen_missed} missed",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.stdout.write(report())
