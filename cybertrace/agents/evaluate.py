"""Measures the agents on labelled fixtures. Run: make evaluate

The fixtures are few and synthetic, so the numbers compare versions; they promise nothing.
"""

import sys
from pathlib import Path

from cybertrace_contracts.names import ObservationType, Polarity, SpeakerRole
from pydantic import BaseModel

from cybertrace.agents import rules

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


def report() -> str:
    lines = []
    for name, numbers in {"Extraction (rules-1)": extraction()}.items():
        shown = ", ".join(f"{key} {round(value, 3):g}" for key, value in numbers.items())
        lines.append(f"{name}: {shown}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.stdout.write(report())
