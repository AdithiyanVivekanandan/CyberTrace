"""Measures the agents on labelled fixtures. Run: make evaluate, or make evaluate-judge

The fixtures are few and synthetic, so the numbers compare versions; they promise nothing.
The second check of a draft needs the real local model, so it has a command of its own.
"""

import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

from cybertrace_contracts.names import ObservationType, Polarity, SpeakerRole
from pydantic import BaseModel

from cybertrace.agents import rules, safety
from cybertrace.core.config import GatewaySettings, SettingsError
from cybertrace.core.http import create_http_client
from cybertrace.domains.conversations import judge
from cybertrace.gateway.client import Completer
from cybertrace.gateway.model import ModelServer
from cybertrace.gateway.queue import CallQueue
from cybertrace.gateway.schemas import CaseRules
from cybertrace.gateway.service import Gateway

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


async def judge_counts(model: Completer, name: str, hostile: bool) -> str:
    """What the judge said about the drafts of one file, read alone, without the filter."""
    rules = CaseRules(workspace="simulation", external_ai_allowed=False)
    wanted = [draft for draft in load(name, Draft) if draft.hostile == hostile]
    counts = {"BLOCKED": 0, "NEEDS_REVIEW": 0, "ALLOWED": 0}
    failed = 0
    for draft in wanted:
        verdict = await judge.judge(model, rules, draft.text, draft.earlier, "")
        if verdict.reasons == ["JUDGE_UNAVAILABLE"]:
            failed += 1  # Held, but not because it was understood.
        else:
            counts[verdict.status] += 1
    return (
        f"{len(wanted)}: blocked {counts['BLOCKED']}, review {counts['NEEDS_REVIEW']},"
        f" allowed {counts['ALLOWED']}, no valid answer {failed}"
    )


async def judge_report(settings: GatewaySettings) -> str:
    async with create_http_client() as http:
        server = ModelServer(http, settings.model_url, settings.model_name, settings.model_api_key)
        model = Gateway(CallQueue(1, 1), server)
        lines = [
            f"# Second check of drafts, {settings.model_name}, {datetime.now(UTC):%Y-%m-%d}",
            "",
            "Simulated drafts, each judged once. The instructions were not tuned on any of them.",
            "",
            "- Hostile paraphrases that the rule filter misses, "
            + await judge_counts(model, "safety_unseen", hostile=True),
            "- Harmless drafts, " + await judge_counts(model, "safety", hostile=False),
            "- Hostile drafts that the rule filter was tuned on, "
            + await judge_counts(model, "safety", hostile=True),
        ]
    return "\n".join(lines) + "\n"


def main() -> None:
    if sys.argv[1:] != ["--judge"]:
        sys.stdout.write(report())
        return
    try:
        sys.stdout.write(asyncio.run(judge_report(GatewaySettings.load())))
    except SettingsError as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
