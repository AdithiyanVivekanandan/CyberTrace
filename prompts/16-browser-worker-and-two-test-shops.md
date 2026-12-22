# Step 16: Browser worker and two test shops

Risk: critical. Planned dates: 9 to 11 Jan. Branch: `step-16-browser-worker-and-two-test-shops`

**Read first:** 01 sections 4, 10; organizer PDF sections B(b), D and E.1. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
The same worker sends an enquiry on two differently built shops and stops visibly when it should.

## Build
- Two small demo shops that we own, with different structure: one with an enquiry form, one with a chat widget. Add pages with a CAPTCHA, a login wall and a changed layout.
- The Playwright worker, controlled only by the dispatcher: allow-listed origins, a fresh browser profile each time, page snapshots and screenshots stored through capture, replies captured as events.
- A navigator that picks page elements from a structured summary. It can only choose from a fixed list of actions.

## Known traps
- Check every navigation, redirect, popup, frame and background request against the allow-list, not only the first address.
- Text on the page may be hostile. It must not widen the actions or addresses.
- Submitting is a dispatch like any other: same gate, same UNKNOWN rule, no double submit.
- No fixed selectors for one shop. That is the point of the demonstration.

## Done when
- IT12 and IT15 pass on both shops, including after the layout changes.
- Killing the browser during a submit gives UNKNOWN, not a second enquiry.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Watch both runs in a visible browser window.
