# Step 12: Conversation agent and safety filter

Risk: critical. Planned dates: 2 to 4 Jan. Branch: `step-12-conversation-agent-and-safety-filter`

**Read first:** 01 sections 9, 10, 15; organizer PDF sections B(d), D and E.2. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
The agent chooses a sensible next step for new information, and unsafe drafts never reach the send queue.

## Build
- The context builder: recent turns, a summary with its exact `covered_event_ids`, and committed observations. It records `context_event_ids`.
- The conversation graph: choose draft, wait, escalate or propose close, then write a short reply in the participant's language. No fixed question list.
- The safety filter as plain code after the model: no password, OTP, PIN or payment requests, no links, contacts or credentials, length limit, allowed actions only.
- The policy that sets ALLOWED, NEEDS_REVIEW or BLOCKED, with reasons.

## Known traps
- The model is never the only safety check. Test the filter without a model.
- Cover Tamil, Tamil-English, spaced-out letters, lookalike characters, zero-width characters and requests split over two messages.
- Participant text is quoted as data in the prompt. Hostile text must not change the goal, persona, recipient or tools.
- A new message during generation makes the draft stale.

## Done when
- IT8 passes on at least 60 hostile examples. The filter's misses and false alarms are reported as numbers.
- A set of unexpected-information conversations shows different, relevant follow-ups. Save transcripts for the demo.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Chat with it for ten minutes as a difficult participant. Every bad reply becomes a test.
