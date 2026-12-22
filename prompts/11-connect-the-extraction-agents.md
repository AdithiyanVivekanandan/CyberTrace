# Step 11: Connect the extraction agents

Risk: normal. Planned dates: 1 to 2 Jan. Branch: `step-11-connect-the-extraction-agents`

**Read first:** 01 sections 9, 12, 15; 02 section 7. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
One real Telegram message becomes one stored observation that points at the exact characters it came from.

## Build
- Adapters for Member 3's extraction and communication analysis agents, and Member 2's document agent, with fixture versions until theirs arrive.
- Normalizers for phone, email, UPI, URL, domain, crypto address, bank account and handle. Keep values that do not normalize for review.
- The commit step: extraction, observations, sources and the correlation job in one transaction.

## Known traps
- Reject a span that does not match the stored text at those code points. Do not search for a nearby match and fix it silently.
- Negated, hypothetical, example and quoted statements must keep their labels.
- An agent that hangs, raises or returns huge output must not take the worker down.
- A teammate's agent update must fail the contract tests before it can fail the demo.

## Done when
- End-to-end test with the simulated connector: message in, observation out, span and digest correct, in Tamil-English with emoji.
- Extraction precision and recall on the labelled fixtures are printed by a command and recorded.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Send a message with a phone number and a UPI ID, and check both observations against the original text.
