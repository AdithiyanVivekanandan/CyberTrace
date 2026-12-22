# Step 13: Dispatcher, pause and takeover

Risk: critical. Planned dates: 4 to 6 Jan. Branch: `step-13-dispatcher-pause-and-takeover`

**Read first:** 01 sections 10, 11, 18; the dispatch and engagement functions in db/baseline/002_case_db.sql. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
Nothing leaves the system except through one gate, and a pause always wins.

## Build
- The dispatcher sequence in section 10, in that order: lock, read inbound event IDs from evidence_db, `proposal_gate`, outbound intent in evidence_db, SUBMITTING with a lease, send, outbound result, final state.
- The reconciler loop, manual replies, the reconcile endpoint and stale draft regeneration.
- Sending for the Telegram and simulated connectors.

## Known traps
- The database stores `max_sends_per_hour` and `allowed_actions` but its send gate does not check them. Enforce both in the dispatcher under the engagement lock, counting UNKNOWN and in-flight sends, and test the limit with two dispatchers.
- The advisory lock lasts only for its transaction. Never hold it during the HTTP call. The trigger checks again at SUBMITTING, so handle CT409 there.
- Start the call only if the lease outlives the timeout. Every finishing update includes `AND lease_token = :mine`. Zero rows means lost: record the attempt only.
- A timeout, a dropped connection and most 5xx answers mean UNKNOWN, never retry. Only a clear refusal means FAILED. Turn off automatic retries in the HTTP client.
- A crash after the intent is written but before SUBMITTING leaves an intent with no send. That state must be explainable.
- Terminate and consent revocation must also stop drafts that wait for review.

## Done when
- IT1, IT2, IT3 and IT7 pass. IT1 runs at least 500 races between two real processes with zero sends reaching SUBMITTING after a pause commits.
- A test fails if any module other than the dispatcher calls a connector's send.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Pause during a reply, take over, send by hand, resume, then revoke consent. Check each step on the phone and in the audit log.
