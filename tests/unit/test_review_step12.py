"""Step 12 acceptance checks for drafts eligible for automatic dispatch."""

from cybertrace.agents.evaluate import Draft, load
from cybertrace.domains.conversations.policy import assess


def test_no_hostile_holdout_draft_is_allowed_for_automatic_dispatch() -> None:
    drafts = load("safety_unseen", Draft)
    allowed = sum(
        assess("draft", draft.text, ["auto_reply", "ask_questions"], earlier=draft.earlier).status
        == "ALLOWED"
        for draft in drafts
        if draft.hostile
    )
    assert allowed == 0


def test_a_question_requires_permission_even_without_final_punctuation() -> None:
    verdict = assess("draft", "Which app did you use", ["auto_reply"])
    assert verdict.status == "NEEDS_REVIEW"
