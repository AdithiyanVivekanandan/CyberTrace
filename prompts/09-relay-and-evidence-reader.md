# Step 09: Relay and evidence reader

Risk: critical. Planned dates: 30 Dec. Branch: `step-09-relay-and-evidence-reader`

**Read first:** 01 sections 8, 6; 02 sections 5, 7. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
Every captured event reaches case_db exactly once and starts exactly the jobs the routing table lists.

## Build
- The relay: lease outbox rows, write inbox, account, thread, turn, jobs, audit and UI event in one case_db transaction, then mark the row delivered.
- Deterministic `work_key` values so a replay cannot create a second job.
- The one-minute sweep for events with no inbox row, and the alert for old outbox rows.
- The evidence reader used by workers: checks the digest, writes custody, returns canonical text.

## Known traps
- The two databases never share a transaction. Test a crash on both sides of the gap.
- Bot, investigator and system events must never start a conversation job. Use the routing table, not `if` statements.
- An edit re-evaluates only if it touches the latest turn. A delete invalidates waiting drafts and flags findings.
- One bad event must not stop the events behind it.
- `capture_seq` is for ordering only. Never use the highest value as proof that everything arrived.

## Done when
- IT4 passes by killing the real process, not by raising an exception. Two relays together create no duplicates.
- A digest mismatch stops processing, writes custody and raises an alert.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Stop the relay, send three messages, start it, and check that three turns and the right jobs appear.
