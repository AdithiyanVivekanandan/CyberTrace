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
