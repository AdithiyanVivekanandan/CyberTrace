"""Step 12 fix re-review: a transcript carries the agent's own replies on."""

import asyncio

import pytest

from cybertrace.agents import transcripts
from cybertrace.agents.team import build_team
from cybertrace.domains.conversations import policy
from tests.integration.worker.harness import ScriptedModel, reply


@pytest.mark.parametrize("auto_send", [False, True])
def test_the_next_turn_sees_the_previous_reply(
    monkeypatch: pytest.MonkeyPatch, auto_send: bool
) -> None:
    monkeypatch.setattr(policy, "AUTO_SEND", auto_send)
    model = ScriptedModel(reply("draft", "Which app is it?"))
    asyncio.run(transcripts.record(build_team().conversation, model, ["hello", "and then"]))
    assert "Which app is it?" in model.calls[-1].model_dump_json()
