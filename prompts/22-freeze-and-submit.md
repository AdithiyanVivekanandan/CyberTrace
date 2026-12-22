# Step 22: Freeze and submit

Risk: normal. Planned dates: 25 to 28 Jan. Branch: `step-22-freeze-and-submit`

**Read first:** organizer PDF section F; 01 section 20; docs/PROGRESS.md. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
A tagged release that a stranger can install, with documents that match the tested behaviour.

## Build
- README with install, run and demo steps, the connector documents, the list of external services and permissions, sample records, an example report, and the limitations list.
- A fresh-machine install test from the README alone.

## Known traps
- State only what a test or a recording proves. Simulated items are labelled.
- Search the whole git history for secrets and personal data, not only the current files.

## Done when
- A clean install passes `make check` and the demo command. The commit is tagged `v1.0`.
- After the tag, only a fix for a failing demonstration is allowed, with a test.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Give the README to a teammate and watch silently while they install it.
