# Step 17 review

## Round 1 · Review APIs and live updates

23 December 2026. Reviewed commit `c0c9ba6` as it stands at `87896b8`. The reviewer is the model that wrote this code, so this is **not an independent review**.

**P1 — A decided finding or link can be decided again.** `cybertrace/domains/intelligence/dashboard.py:90`. 01 section 11 allows PENDING or DEFERRED to ACCEPTED, REJECTED or DEFERRED. Only SUPERSEDED is refused, so an accepted link can later be rejected, and a rejected finding accepted. Test: `test_a_decided_item_cannot_be_decided_again`. Smallest fix: refuse accept, reject and defer from any other state. A correction stays allowed from any state but SUPERSEDED.

**P1 — An accepted link outlives its support.** `cybertrace/domains/intelligence/dashboard.py:98`. A link may be accepted while its finding is PENDING. Rejecting or correcting that finding afterwards leaves the link ACCEPTED, against 01 section 12. The same happens when both reviews run at once. Tests: `test_an_accepted_link_does_not_outlive_its_support`, `test_a_link_accepted_while_its_support_is_rejected_does_not_stay`. Smallest fix: in the review's transaction, lock the link versions the finding supports and set the accepted ones to SUPERSEDED.

**P1 — Updates are lost when a quiet stream reconnects.** `cybertrace/domains/stream/service.py:126`. A stream that has sent no update has given the browser no id. It ends after five minutes, the browser reconnects without `Last-Event-ID`, and whatever happened in between is skipped. Test: `test_a_stream_that_sent_nothing_can_still_be_resumed`. Smallest fix: send the starting id in the first frame.

**P2 — Expired replies stay in the review queue.** `cybertrace/domains/conversations/dashboard_repo.py:41`. A reply lives 30 minutes. After that it is still listed as NEEDS_REVIEW and answers 409 to both decisions. Every reply now needs a person, so this will happen. Test: `test_an_expired_reply_is_not_listed_as_waiting`. Smallest fix: report it as EXPIRED when listing.

Checked and found sound: membership before every evidence read; receipts with another case's event refused; custody for every text read; cross-case matches only for members and supervisors; proposal review against epoch, draft digest and row lock; request keys bound to the path; update numbers taken under a row lock, so none commits late; a stream ends with its session or membership and does not extend the idle time; the new functions are revoked from PUBLIC. NUL bytes and lone surrogates get 422.

Not checked: the dashboard against these endpoints, and many streams at once.

`make check` on `87896b8` ended with `1236 passed in 79.81s` and `make check: all gates passed`. `.venv/bin/pytest -q tests/integration/api/test_review_step17.py tests/unit/test_review_transcripts.py tests/integration/worker/test_review_step10.py` then ended with `10 failed, 4 passed`.

VERDICT: fix needed

### Answer (builder, 23 December 2026)

All four reproduced with the review tests, then fixed. `make check` ended with `1250 passed` and `make check: all gates passed`.

- P1, decided twice: fixed in `10f6785`. A mistaken acceptance can now only be changed by correcting the finding. A link has no correction, so a wrong decision on a link stands until step 18 makes a new revision.
- P1, link outlives its support: fixed in `10f6785`. An accepted link becomes SUPERSEDED and the dashboard is told. No review row is written, because nobody reviewed the link.
- P1, quiet stream: fixed in `724054d`.
- P2, expired replies: fixed in `472afb1`.

## Round 2 · Branch-tip review, steps 01–21

Reviewed branch `step-17-review-apis-and-live-updates` at `7de09cb79b3f132079de7d649782c0c3f56616dd`.

### Review APIs and live updates

Checked API access-matrix coverage, atomic review decisions, competing reviewers, revocation/logout, invalid reconnection cursors, and 1,000 event deliveries with reconnections.

The old double decision, withdrawn support and quiet-stream findings have fixes on this tip with real-regression coverage. The final frontend and high fan-out acceptance runs remain open.

Reviewed the `git diff main...HEAD` scope and the step delta.

`make check` exited 0. Final line `make check: all gates passed`.
- `TOTAL checks=162 failed=0`
- `LATER REVISIONS checks=109 failed=0`
- `1250 passed in 93.99s (0:01:33)`

This branch predates steps 14–16 in Git history, as documented in PROGRESS.md. Its own `main...HEAD` diff and its dedicated review/API tests establish step 17 independently of the later connector, intake and browser work.

VERDICT: clean
