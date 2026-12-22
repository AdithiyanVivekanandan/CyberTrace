# Step 14: Second live platform and the other connectors

Risk: critical. Planned dates: 6 to 8 Jan. Branch: `step-14-second-live-platform-and-the-other-connectors`

**Read first:** 01 sections 8, 10; organizer PDF sections B(a), C, D and E.1. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
A second platform works live, and every other required platform has an honest connector and status.

## Build
- WhatsApp Cloud API first, or Messenger if WhatsApp access fails: challenge, signature over the raw body, batches, delivery statuses, sending.
- Connector implementations for the remaining platforms the organizer lists (Messenger, Instagram, X), tested against fixtures and marked not live, each with supported functions, status and missing access.
- The verification run that sets `verified_live_at` only after a real round trip, and the connection status endpoint.
- `docs/connectors/<name>.md` for each: API, permissions, limits, setup, current status.

## Known traps
- Read the current official API documentation before coding. Versions, permissions and the reply time window change.
- One Meta delivery can hold several messages for several threads. Status updates can arrive before the send call returns, and out of order.
- If the platform's reply window is closed, block the send with a clear reason.
- Fixtures never set a live status, on any path.

## Done when
- The connector test suite runs the same checks on every connector.
- IT11 passes on two live platforms with consenting participants, or PROGRESS.md states exactly what access is missing.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Record the screen on the day the round trip first works. It is submission evidence F.5.
