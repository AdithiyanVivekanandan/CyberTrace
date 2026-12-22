# Step 21: Whole-system audit and failure drills

Risk: critical. Planned dates: 19 to 24 Jan. Branch: `step-21-whole-system-audit-and-failure-drills`

**Read first:** 01 sections 2, 18, 20; docs/PROGRESS.md; all of docs/reviews. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
Find what the single steps could not see.

## Build
- One command that runs all six organizer demonstrations end to end with simulated connectors.
- Failure drills as scripts: kill each process, stop PostgreSQL, take the model offline, fill the disk path, drop the network during a send.
- A two-hour soak run at demo scale that then checks for duplicates, lost events, stuck jobs, leaked connections and growing memory.
- A requirements table: every organizer clause, the code, the test, and its honest status.

## Known traps
- Report problems first. Fix them one at a time on their own branches, each with a failing test.
- Do not refactor working code here.

## Done when
- All IT tests, drills and the soak run pass, or the table says exactly which do not.
- No open P0 or P1 in `docs/reviews`.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Rehearse all six demonstrations twice with consenting participants on the two live platforms.
