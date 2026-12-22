# Step 18: Correlation and cross-case matches

Risk: normal. Planned dates: 12 to 13 Jan. Branch: `step-18-correlation-and-cross-case-matches`

**Read first:** 01 section 12; 02 section 7. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
The same identifier in two conversations becomes one reviewable link, and never a claim of identity.

## Build
- The correlation job: exact matching first, then trigram matching, then Member 4's agent for context. Link versions with support.
- The cross-case endpoint on `intel.cross_case_matches`.

## Known traps
- One run per case. Work that arrives during a run must trigger another run, not get lost.
- Correcting or rejecting an observation must update the links built on it.
- Very common values must not create thousands of links. Set a limit and record when it applies.
- Cross-case results must not reveal that a match exists in a case the user may not see.

## Done when
- Demonstration E.4 passes on two platforms. Two extractions finishing together give one link.
- The access test covers member, non-member, supervisor and another tenant.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Use the same UPI ID in two chats and a near-miss in a third. Check exact and weak are shown apart.
