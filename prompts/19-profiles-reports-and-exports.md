# Step 19: Profiles, reports and exports

Risk: critical. Planned dates: 13 to 16 Jan. Branch: `step-19-profiles-reports-and-exports`

**Read first:** 01 section 13; organizer PDF sections B(h), B(k), B(l), B(m), C and E.6. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
A report where every statement opens its source, built from a frozen snapshot.

## Build
- Snapshots, the profiling and fraud classification agent, report versions, release, and server-side PDF, CSV, XLSX, JSON and evidence ZIP with stored digests.
- Output that covers every record in organizer section C.

## Known traps
- Rendering reads only the snapshot. Changing live data afterwards must not change a re-render.
- Fix the dates, IDs and font settings that make PDF and XLSX files differ between runs, or compare the content digest and say so.
- Text starting with `=`, `+`, `-` or `@` can run as a formula in spreadsheets. Neutralize it without changing the stored evidence.
- Escape participant text in PDF markup. Include fonts that render Tamil correctly, and look at the page.
- A statement with no citation, or one outside the snapshot, is rejected. Unreviewed AI output is labelled.
- An incomplete snapshot can never be released.

## Done when
- IT14 and IT17 pass. A changed export fails its digest check.
- A test follows every citation in a sample report back to its evidence.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Read a full report as if you were the judge. Open five random citations.
