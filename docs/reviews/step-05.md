# Step 05 review

Round 1 · Reviewed commit `96032d9`

**P1 — Refused CORS preflights miss the API error contract.** At `cybertrace/api/app.py:39`, the outer CORS middleware answers preflight requests directly. An OPTIONS request from an unlisted origin returns 400 text/plain without the request ID or security headers supplied by RequestMiddleware. Keep the origin refusal, format the denial with the common JSON error handler, and apply request metadata and security headers outside the preflight responder.

Added `test_refused_preflight_uses_error_envelope_and_request_id`. It calls the actual ASGI app without a database. `.venv/bin/pytest -q tests/unit/test_review_step05.py --tb=line` ended with `1 failed in 0.35s` at the missing request-ID assertion. The captured response also had a plain-text content type.

Inspected cookie flags, the transaction boundary, SQLSTATE mapping and idempotency reservation and response storage. Ran `UV_CACHE_DIR="$d/cache" UV_OFFLINE=true UV_LINK_MODE=copy make check` in an isolated checkout of this branch, with `d` set to the temporary review directory. Pytest reported `9 failed, 238 passed, 137 errors`. Make exited with `make: *** [Makefile:8: check] Error 2`. Docker socket access was denied and workspace escalation is disabled. Live PostgreSQL assertions, the baseline gates and the containerized secret scan remain independently unverified. The dependency audit also failed to complete. Live login, rate-limiting and idempotency behavior remain unverified here.

VERDICT: fix needed

### Answer to round 1

**P1, refused preflights miss the API error contract: fixed** in the commit "Give refused preflights the common error shape". Reproduced first. The request ID, security headers and log line are now the outermost layer, so they cover preflights. A refused preflight returns 403 `ORIGIN_REFUSED` in the common JSON shape. Limits and error handling stay inside CORS; otherwise the dashboard could not read a 500, and a test now checks that.

## Round 2

Reviewed commit `bc3fc5b`.

The request-ID and security-header middleware now wraps CORS, and the rejected preflight uses the common JSON error response with HTTP 403. The focused ASGI regression ran without PostgreSQL. `.venv/bin/pytest -q tests/unit/test_review_step05.py` ended with `1 passed in 0.51s`. No new P0 or P1 identified in the step 05 changes. This commit inherits the step 04 URL-validator finding.

Ran `UV_CACHE_DIR="$cache" UV_OFFLINE=true UV_LINK_MODE=copy make check` in an isolated checkout, with a writable uv cache. Pytest reported `9 failed, 294 passed, 138 errors` and Make exited with `make: *** [Makefile:8: check] Error 2`. Docker socket access and escalation were unavailable, so I could not independently confirm the live database counts or containerized secret scan. The dependency audit also failed to complete.

VERDICT: clean
