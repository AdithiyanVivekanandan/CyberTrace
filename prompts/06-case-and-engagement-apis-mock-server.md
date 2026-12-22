# Step 06: Case and engagement APIs, mock server

Risk: normal. Planned dates: 27 to 28 Dec. Branch: `step-06-case-and-engagement-apis-mock-server`

**Read first:** 01 sections 5, 10, 11, 14; 02 section 4. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
Investigators can create cases, members, leads, participants, consent, engagements and routes through the API, and Member 4 has a mock server.

## Build
- The Auth, Cases, Leads and participants, Engagements and Connections endpoints from 01 section 14, on the existing definer functions.
- `openapi.json` exported, committed and checked for drift.
- A mock server that serves fixture responses for every endpoint, status and error, including the ones built later.

## Known traps
- Engagement changes go only through `control.engagement_command` and `control.revoke_consent`. Return the new epoch and mode.
- Another case's ID returns 404, not 403, for reads.
- Never return `secret_ref` values or anything that hints whether a secret exists beyond the connection's state.

## Done when
- A table-driven test runs every endpoint as lead, member, viewer, non-member, supervisor, disabled user and another tenant, with the expected result for each. A new endpoint without a row in the table fails the test.
- Wrong epoch gives 409, and a repeated command key returns the first result.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Give Member 4 the mock server command and `openapi.json`.
