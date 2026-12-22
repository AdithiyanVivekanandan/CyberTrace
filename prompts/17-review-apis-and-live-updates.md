# Step 17: Review APIs and live updates

Risk: normal. Planned dates: 10 to 11 Jan. Branch: `step-17-review-apis-and-live-updates`

**Read first:** 01 sections 12, 14; 02 section 4. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
Member 4 can build every screen on real endpoints.

## Build
- The Conversations, Proposals, Intelligence, Evidence, Jobs and audit, and Remarks endpoints from 01 section 14.
- The live update stream from `audit.ui_events` with `Last-Event-ID`.

## Known traps
- A review and its status change happen in one transaction. Two reviewers at once: one wins, the other gets 409.
- Losing membership or logging out closes an open stream promptly.
- Sequence numbers must not skip events that commit late. Check how `audit.emit` assigns them before you rely on the order.
- Downloads go through the two case-checked functions, with a safe content type and forced download.

## Done when
- IT16 passes. The access table from step 06 covers every new endpoint.
- A client that disconnects at random points for 1,000 events ends with every event once and in order.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Ask Member 4 to switch from the mock server to the real API and list what breaks.
