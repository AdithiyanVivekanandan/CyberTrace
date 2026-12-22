# Step 08: Capture, simulated and Telegram connectors

Risk: critical. Planned dates: 29 to 30 Dec. Branch: `step-08-capture-simulated-and-telegram-connectors`

**Read first:** 01 sections 6, 8; 02 sections 2, 5. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
A real Telegram message is stored as untouched evidence exactly once, before Telegram gets its 200.

## Build
- One connector interface: verify, parse into elements, send, capabilities, status. Then the simulated connector and Telegram.
- The capture app on its own port with `POST /hooks/{connection_id}` following the numbered steps in section 8, plus a polling mode for Telegram that uses `channel.poll_cursors` for days without a public address.
- Rejection rows for a bad signature, unknown connection, unrouted thread, revoked route, too large and malformed.
- The mixed-batch rule: any out-of-scope element means a filtered projection is stored, never the wrapper.

## Known traps
- Check the provider's current official documentation for headers and limits. Compare secrets in constant time. Hash the raw bytes as received, before any parsing.
- Stop reading a body once it passes the limit. Do not trust Content-Length.
- Redelivery with the same bytes, redelivery with different bytes, and an edit are three different cases.
- If the route lookup or the commit fails, do not return 200.
- Grants decide which process may move the poll cursor. Move it only after the evidence commit.

## Done when
- IT5 and IT6 pass. A crash injected at each point between receive and commit loses nothing and duplicates nothing.
- Capture's logins cannot read case data or message text. Test it.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Create a test bot, message it from your own account, and find the row and its digest. Then send the same update twice.
