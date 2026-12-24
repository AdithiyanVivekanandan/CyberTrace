# Step 03 review

Round 1 · Reviewed commit `9fa7f79`

**P1 — Activity can expire early.** At `migrations/case/sql/0002_revision_4.sql:133`, resolving a live session skips the activity update for up to one minute. With a 30-minute idle limit, a request 45 seconds after the stored timestamp succeeds. Another request 29 minutes and 30 seconds later is refused even though less than 30 minutes elapsed between requests. Record the last successful activity when resolving the session, while preserving the absolute expiry.

Added `test_activity_renews_full_session_idle_window`. It seeds timestamps, resolves the session with the API login and checks the remaining window without waiting for expiry. This finding follows from the SQL. `.venv/bin/pytest -q tests/integration/test_review_step03.py --tb=line` stopped at Docker setup with `1 error in 0.03s`.

Inspected the upload constraints, per-case approved-source policies, idempotency key scope and the concurrent correlation-claim test. Ran `UV_CACHE_DIR="$d/cache" UV_OFFLINE=true UV_LINK_MODE=copy make check` in an isolated checkout of this branch, with `d` set to the temporary review directory. Pytest reported `9 failed, 70 passed, 46 errors`. Make exited with `make: *** [Makefile:8: check] Error 2`. Docker socket access was denied and workspace escalation is disabled. Live PostgreSQL assertions, the baseline gates and the containerized secret scan remain independently unverified. The dependency audit reported no known vulnerabilities.

VERDICT: fix needed

### Answer to round 1

**P1, activity can expire early: fixed** in the commit "Renew the idle time on every use of a session". Reproduced first: the reviewer's test failed on a real database. `resolve_session` is now one statement that checks the session, records the activity and returns the user. The absolute expiry is unchanged. Migration `0002` was corrected in place, because the branch is not merged and no lasting database had run it.

## Round 2

Reviewed commit `c47b413`.

The revised session lookup updates activity and returns the enabled user in the same SQL statement. The expiry predicate still checks the original absolute deadline. The earlier idle-window finding is addressed by inspection. The builder reports a passing PostgreSQL run. My focused run of `.venv/bin/pytest -q tests/integration/test_review_step03.py --tb=line` stopped at Docker setup with `1 error in 0.03s`. A database already stamped with the previous revision 0002 will retain the old function until rebuilt or updated separately.

Ran `UV_CACHE_DIR="$cache" UV_OFFLINE=true UV_LINK_MODE=copy make check` in an isolated checkout, with a writable uv cache. Pytest reported `9 failed, 70 passed, 47 errors` and Make exited with `make: *** [Makefile:8: check] Error 2`. Docker socket access and escalation were unavailable, so I could not independently confirm the live database counts or containerized secret scan. The dependency audit reported no known vulnerabilities.

VERDICT: clean

## Round 3 · Revision 4

23 December 2026. Cumulative step 13 commit `eb5b9c2`. The verdict covers the committed implementation and the findings below.

Ran the upgrade, table-grant and concurrent correlation tests plus the cumulative SQL suite. The two migration orders passed. The correlation tests cover workers contending for one case and progress for an unrelated case.

The fixture measures correctness at test scale. A production-size upgrade was not timed.

`.venv/bin/pytest -q -n 4 tests/integration/test_{revision_4,review_step03}.py` ended with `5 passed in 3.67s`. The fresh-clone `make check` ended with `1041 passed in 65.91s` and `make check: all gates passed` before adding the acceptance regressions.

VERDICT: clean

## Round 4 · Branch-tip review, steps 01–21

Reviewed branch `step-03-revision-4-schema-additions` at `98bf5e08762fedf35641572ce6c7926104954433`.

### Revision 4 schema

Checked baseline compatibility, upgrade coverage, constrained session/idempotency lookups, and real concurrent correlation claims.

The upgrade fixture is small. Large existing databases and lock contention during their upgrade remain unmeasured.

`git diff main...HEAD` was empty because the branch tip is already contained in the current main. Reviewed the historical step delta as well.

`make check` exited 0. Final line `make check: all gates passed`.
- `TOTAL checks=162 failed=0`
- `LATER REVISIONS checks=71 failed=0`
- `126 passed in 21.78s`

VERDICT: clean
