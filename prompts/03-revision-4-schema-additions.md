# Step 03: Revision 4 schema additions

Risk: critical. Planned dates: 24 to 25 Dec. Branch: `step-03-revision-4-schema-additions`

**Read first:** 02 section 8; 01 sections 5, 6, 7; db/baseline SQL for the tables you touch. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
The eight additive changes exist as new migrations with their own tests, and nothing from revision 3 changes behaviour.

## Build
- Uploads as a provider in evidence_db, approved sources, the new job types and agent names, `control.sessions`, `control.idempotency_keys`, document findings (reuse observations with a page number if they fit), and one correlation run per case at a time in `claim_job`.
- For each new table: tenant or case keys, composite foreign keys, row-level security forced on, the smallest grants, an append-only trigger where rows are records.
- SQL tests in the same style as `db/baseline/tests`, using `expect_error` with the exact SQLSTATE.

## Known traps
- Sessions are looked up before any user is known. Use narrow definer functions like the existing ones, pin `search_path`, and store only a SHA-256 of the session token.
- Replacing `claim_job` must keep every existing rule: SKIP LOCKED, lease reclaim, attempt counting, dead letter. Two workers claiming at the same moment must not both get a correlation job for one case, and one busy case must not block another case's jobs.
- `receipts.provider` is checked in several tables. Find every copy of the list.
- An idempotency key belongs to a user and a command. One user's key must never return another user's stored response.
- Adding a new agent or job type must not let `external_model_guard` be skipped.

## Done when
- The 162 baseline checks still pass on the upgraded databases, and every new rule has a passing test and a failing case.
- A test with two real connections proves one correlation run per case.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Ask for the list of new tables with who can read and write each. Compare it with section 8.
