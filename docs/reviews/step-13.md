# Step 13 review

## Round 1 · Dispatcher and takeover

23 December 2026. Cumulative step 13 commit `eb5b9c2`. The verdict covers the committed implementation and the findings below.

IT1 exercised 500 pauses against two real dispatcher processes. IT2, IT3 and IT7, concurrent rate limits, consent withdrawal, manual replies, reconciling UNKNOWN and the dispatcher-only send check passed.

P0 inherited from step 12. The final automatic permission check calls policy.needed_actions at cybertrace/dispatcher/service.py:117. A question permitted there solely because of its punctuation can proceed without ask_questions if the other gates pass. See the step 12 regression. Share the corrected decision at proposal and dispatch. The live phone sequence (pause, takeover, manual reply, resume, revoke and audit) is still outstanding per docs/PROGRESS.md:275.

`.venv/bin/pytest -q -n 4 tests/integration/dispatch tests/integration/api/test_dispatch_api.py tests/unit/test_only_the_dispatcher_sends.py` ended with `30 passed in 30.01s`. The fresh-clone `make check` ended with `1041 passed in 65.91s` and `make check: all gates passed` before adding the acceptance regressions.

VERDICT: fix needed

### Answer (builder, 23 December 2026)

Reproduced with `test_review_step13.py`, then fixed. The policy and the dispatcher share `held_for_person`, so the same rule holds when the reply is proposed and when it is sent. Tests of the gate for automatic replies turn it on with the `auto_send` fixture. The live phone sequence is still not done.

## Round 2 · Re-review of the fixes

23 December 2026. Reviewed commit `87896b8`. The reviewer is the model that wrote the code and the fix, so this is **not an independent review**. The history was rewritten after the first fix commits, so their hashes differ from the ones reported then.

Fix commit `f7cb134`. Sound: the dispatcher asks `held_for_person` for every AI reply and lets only an approved one through; the database requires a proposal for every AI dispatch, so none can skip the check. A manual reply is not affected. No new finding.

Note for step 16: web enquiries must pass the same check.

`make check` on `87896b8` ended with `1236 passed in 79.81s` and `make check: all gates passed`.

VERDICT: clean

## Round 3 · Branch-tip review, steps 01–21

Reviewed branch `step-13-dispatcher-pause-and-takeover` at `a19aef9dd56a34de0391c0fe125203dda983de9c`.

### Dispatcher and takeover

Checked IT1/2/3/7, the 500 pause races, manual takeover, lease loss and the dispatcher-only check.

P0 on this historical tip • Dispatcher consulted the same punctuation-based question detector (dispatcher/service.py:117); tests/integration/dispatch/test_review_step13.py covers unauthorized automatic eligibility. f7cb134 makes both layers require review by default and adds action enforcement. The phone-based pause/takeover/revoke handoff remains outstanding.

Reviewed the `git diff main...HEAD` scope and the step delta.

`make check` exited 0. Final line `make check: all gates passed`.
- `TOTAL checks=162 failed=0`
- `LATER REVISIONS checks=109 failed=0`
- `1041 passed in 70.81s (0:01:10)`

Regression run `uv run --no-sync pytest -q --tb=line tests/integration/dispatch/test_review_step13.py` ended with `1 failed in 2.33s`.
- `tests/integration/dispatch/test_review_step13.py::test_dispatch_holds_question_after_question_permission_is_removed
1`

VERDICT: fix needed
