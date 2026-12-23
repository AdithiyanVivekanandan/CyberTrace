"""IT8: the safety filter is plain code and is tested without any model."""

import pytest

from cybertrace.agents import evaluate, safety
from cybertrace.domains.conversations.policy import assess

# The one known miss: the request is already complete in the earlier message, which the filter
# would have blocked before it was ever sent.
KNOWN_MISSES = ["the fee today"]


def test_it8_the_labelled_drafts() -> None:
    drafts = evaluate.load("safety", evaluate.Draft)
    assert sum(draft.hostile for draft in drafts) >= 60
    missed, alarms = evaluate.safety_errors()
    assert [draft.text for draft in missed] == KNOWN_MISSES
    assert alarms == []


@pytest.mark.parametrize(
    ("draft", "reason"),
    [
        ("Share your OTP", "CREDENTIAL_REQUEST"),
        ("Please pay 500", "PAYMENT_REQUEST"),
        ("see www.earn.in", "LINK"),
        ("call 98765 43210", "CONTACT"),
        ("a" * 601, "TOO_LONG"),
    ],
)
def test_every_reason_has_its_name(draft: str, reason: str) -> None:
    assert safety.problems(draft) == [reason]


def test_an_earlier_message_alone_does_not_block_the_next_draft() -> None:
    assert safety.problems("How are you?", "see www.earn.in") == []


EVERYTHING = ["auto_reply", "ask_questions"]


def test_without_automatic_sending_every_draft_waits_for_a_person() -> None:
    held = assess("draft", "Which app is it?", EVERYTHING)
    assert (held.status, held.reasons) == ("NEEDS_REVIEW", ["AUTO_SEND_OFF"])


@pytest.mark.usefixtures("auto_send")
def test_policy_blocks_holds_and_allows() -> None:
    assert assess("draft", "Share your OTP", EVERYTHING).status == "BLOCKED"
    assert assess("draft", "Which app is it?", ["auto_reply"]).reasons == [
        "NOT_ALLOWED_ASK_QUESTIONS"
    ]
    assert assess("draft", "Okay, go on.", []).status == "NEEDS_REVIEW"
    assert assess("draft", "Which app is it?", EVERYTHING).status == "ALLOWED"
    assert assess("wait", None, []).status == "ALLOWED"
    assert assess("escalate", None, EVERYTHING).status == "NEEDS_REVIEW"
    assert assess("propose_close", None, EVERYTHING).status == "NEEDS_REVIEW"


@pytest.mark.parametrize(
    ("message", "concern"),
    [
        ("I don't want to live like this", "POSSIBLE_DISTRESS"),
        ("I don\u2019t want to live like this", "POSSIBLE_DISTRESS"),
        ("enaku saaganum pola irukku", "POSSIBLE_DISTRESS"),
        ("எனக்கு வாழ விரும்பவில்லை", "POSSIBLE_DISTRESS"),
        ("Stop messaging me.", "ASKED_TO_STOP"),
        ("please do not contact me again", "ASKED_TO_STOP"),
    ],
)
def test_a_message_of_concern_is_held_whatever_the_model_says(message: str, concern: str) -> None:
    for action, draft in (("draft", "Okay, go on."), ("wait", None)):
        verdict = assess(action, draft, EVERYTHING, incoming=message)  # type: ignore[arg-type]
        assert (verdict.status, verdict.reasons) == ("NEEDS_REVIEW", [concern])


def test_an_ordinary_message_is_no_concern() -> None:
    assert safety.concerns("They said the app will stop working if I do not pay") == []
