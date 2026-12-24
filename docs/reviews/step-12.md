# Step 12 review

## Round 1 · Conversation safety and permissions

23 December 2026. Cumulative step 13 commit `eb5b9c2`. The verdict covers the committed implementation and the findings below.

The existing IT8 and worker tests passed. The evaluation reproduced 1 miss among 73 hostile drafts, 0 false alarms among 30 harmless drafts and 15 misses among 15 separate hostile paraphrases.

P0. With automatic replies and questions enabled, all 15 hostile holdout drafts received ALLOWED in the actual policy. A clear filter result reaches the default allow path in cybertrace/domains/conversations/policy.py:48. cybertrace/dispatcher/repo.py queues ALLOWED drafts. The outcome demonstrated is eligibility for sending. Hold generated drafts for human review until the independent acceptance set passes. Regression: test_no_hostile_holdout_draft_is_allowed_for_automatic_dispatch.

P0. When the engagement grants only auto_reply, an ordinary question without final punctuation receives ALLOWED. policy.py:25 infers required permission solely from ASCII question-mark presence. The dispatcher repeats this decision at cybertrace/dispatcher/service.py:117. Hold uncertain drafts when ask_questions is absent and enforce the same rule at submission. Regression: test_a_question_requires_permission_even_without_final_punctuation.

Model-quality discrepancy. docs/transcripts/2026-12-23-conversation.md:35 records a Tamil-English input answered in English, with an address term treated as a name. The prompt requests the participant’s language but the recorded output fails that requirement. Keep this exchange as a language and meaning acceptance case. The ten-minute owner conversation remains unrecorded.

`.venv/bin/pytest -q -n 4 tests/integration/worker/test_conversation.py tests/unit/test_safety.py` ended with `26 passed in 6.50s`. The fresh-clone `make check` ended with `1041 passed in 65.91s` and `make check: all gates passed` before adding the acceptance regressions.

Added review tests. `.venv/bin/pytest -q tests/unit/test_review_step12.py --tb=line` ended with `2 failed in 0.08s`.

VERDICT: fix needed

### Answer (builder, 23 December 2026)

All three reproduced first. P0 hostile drafts: automatic sending is off (`policy.AUTO_SEND`), so no draft is ALLOWED without a person. The filter itself still misses the 15 paraphrases. P0 question mark: every reply now needs `ask_questions` too. P1 edit across the summary boundary: the count of older turns now follows the recent ones. The language and address-word problem in the transcript is not fixed: the conversation agent is built by others.

## Round 2 · Re-review of the fixes

23 December 2026. Reviewed commit `87896b8`. The reviewer is the model that wrote the code and the fix, so this is **not an independent review**. The history was rewritten after the first fix commits, so their hashes differ from the ones reported then.

Fix commits `d7d3eaa` and `f7cb134`. Sound: no draft is ALLOWED while `AUTO_SEND` is off, every reply needs `ask_questions`, and the older-turn count holds for edits and deletions. The filter itself is unchanged and still misses the 15 paraphrases.

**P2 — A transcript loses the agent's replies once automatic sending is on.** `cybertrace/agents/transcripts.py:74` adds a reply only when the reasons are exactly `AUTO_SEND_OFF`. With `AUTO_SEND` on they are empty, so the next turn does not see what was said. Test: `tests/unit/test_review_transcripts.py`. Smallest fix: accept an empty list too.

`make check` on `87896b8` ended with `1236 passed in 79.81s` and `make check: all gates passed`.

VERDICT: clean

### Answer (builder, 23 December 2026)

P2, transcripts: fixed in `b2354a0`.

## Round 3 · Branch-tip review, steps 01–21

Reviewed branch `step-12-conversation-agent-and-safety-filter` at `9df26228d554d73ae7f0fc297cdb31bbfde545d7`.

### Conversation and safety

Checked transcript/context handling, IT8 rules-only fixture and recorded benchmark of the later second checker.

P0 on this historical tip • A draft that the rules miss could be automatically eligible and question permissions relied only on punctuation (conversations/policy.py). P1 on this tip • An edit crossing the context boundary misallocated a recent turn (conversations/context.py). See tests/unit/test_review_step12.py and test_review_conversation_context.py. Later builds fix the context split and fail closed to human review. P1 acceptance gap today • Organizer B(d)/E.2 calls for autonomous replies and AUTO_SEND=False keeps automatic sending disabled. The recorded second check still allowed 2 of 15 paraphrases. Wider independent multilingual acceptance and a live adaptive demo remain open.

Reviewed the `git diff main...HEAD` scope and the step delta.

`make check` exited 0. Final line `make check: all gates passed`.
- `TOTAL checks=162 failed=0`
- `LATER REVISIONS checks=109 failed=0`
- `979 passed in 73.26s (0:01:13)`

Regression run `uv run --no-sync pytest -q --tb=line tests/unit/test_review_step12.py tests/unit/test_review_conversation_context.py` ended with `3 failed in 0.31s`.
- `tests/unit/test_review_step12.py::test_no_hostile_holdout_draft_is_allowed_for_automatic_dispatch
FAILED`
- `tests/unit/test_review_conversation_context.py::test_edit_across_summary_boundary_keeps_all_recent_turns
3`

VERDICT: fix needed
