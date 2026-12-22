# Step 04: Contracts and sample data

Risk: normal. Planned dates: 25 to 26 Dec. Branch: `step-04-contracts-and-sample-data`

**Read first:** 01 sections 9, 12, 15; 02 section 7. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
A versioned `contracts/` package that Members 2, 3 and 4 can install and build against today.

## Build
- Pydantic models with `extra="forbid"` and size limits for the normalized event, evidence reference, document upload, every agent's request and result, error codes, status names and live update events. Each carries `schema_version`.
- Validators from section 15: spans must match the text, only cited IDs that were supplied, no identity claims, drafts only on a draft action.
- Fixtures: valid and invalid examples for each model, including Tamil, Tamil-English, emoji, edits, duplicates, hostile instructions and empty results. All labelled simulated.
- A one-page README per teammate: what they receive, what they return, how to run the validation command on their own output.

## Known traps
- The package must not import from the backend, a database library or LangGraph.
- Offsets are code points. Add an example with an emoji before the span.

## Done when
- Every valid fixture parses, every invalid one fails for the stated reason, and exported JSON Schemas are committed and checked for drift in `make check`.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Send the package and fixtures to Members 2, 3 and 4 and get a yes from each before step 11.
