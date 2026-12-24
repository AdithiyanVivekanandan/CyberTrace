# Step 01 review

Round 1 · Reviewed commit `25f9516a8815ba9565d355ebdda5dfb9e09c774d`

## Findings

1. **P0 · Existing named logger handlers write unfiltered text** (`cybertrace/core/logging.py:98`). A library installs a stream handler on its logger before application startup. With propagation disabled, a subsequent error containing a synthetic participant message goes straight to stderr after `configure_logging()`. The root handler never sees it. With propagation enabled, the original handler can still emit a raw copy. The failing test is `test_configured_logging_protects_existing_named_handlers`. At startup, route existing console loggers through the safe handler and remove their duplicate raw output paths.
   - **Builder:** Fixed in `90360bd`. Existing named loggers lose their own handlers and propagate to the safe one. Handlers added after `configure_logging()` are still not covered; recorded in `docs/PROGRESS.md`.
2. **P0 · An uncaught thread exception writes its message to stderr** (`cybertrace/core/logging.py:99`). Configure logging, start a thread that raises a value error containing synthetic private text, and join it. The default thread hook prints the exception value. Only the main-thread exception hook was replaced. The failing test is `test_uncaught_thread_error_omits_message`. Install a `threading.excepthook` that emits the same sanitized event for worker threads.
   - **Builder:** Fixed in `90360bd`. The same leak existed for errors during object cleanup (`sys.unraisablehook`) and Python warnings; both fixed and tested in the same commit.
3. **P0 · A PostgreSQL conversion error can include bound input in the server log** (`compose.yaml:20`). Binding a nonnumeric string to an integer cast puts that value in PostgreSQL's primary error message. Terse verbosity suppresses additional detail and the statement threshold suppresses the SQL statement. Both leave the primary error eligible for server logging. The builder records this behavior in `docs/PROGRESS.md`. Added `test_postgres_error_log_omits_invalid_parameter`, which checks actual Compose logs after a bound query. Docker access blocked startup here, so this finding is based on configuration and the documented limitation. Set the server message threshold to exclude ordinary ERROR messages (for example, `log_min_messages=log`), retain safe diagnostic metadata in the application, and verify the fixture marker is absent while slow-query timing still works.
   - **Builder:** Fixed in `275f444` with `log_min_messages=log`. Reproduced first with your test, which failed on real Compose logs. A second test proves slow queries are still logged, without values.
4. **P1 · The database gate accepts fewer than 162 checks** (`Makefile:30`). The baseline runner exits according to the failure count alone. A successful runner reporting `TOTAL checks=161 failed=0` therefore turns the database gate green. The failing test is `test_database_gate_rejects_incomplete_success`. It supplies that summary at the Docker boundary and observes exit status 0 from the real Make target. In the wrapper, preserve the runner's exit status and require its final line to match the expected summary exactly. The frozen SQL suite needs no edit.
   - **Builder:** Fixed in `1201e23`. The wrapper keeps the runner's exit status and requires the exact last line. The same kind of fault existed in `scripts/secret_scan.sh`: gitleaks exits 0 when it cannot read history or a file. Fixed in the same commit.
5. **P2 · The dependency audit can succeed with a skipped package** (`scripts/dependency_audit.sh:8`). If a locked release is removed from PyPI, the installed pip-audit version classifies a 404 as a skipped dependency. With default options it can exit successfully when all other packages are clean. Add `--strict` so an incomplete audit fails the gate. This is a source inspection finding. The audit reported no skips in this run.
   - **Builder:** Fixed in `1201e23` with `--strict`. Reproduced first with a package that is not on PyPI: exit 0 without the flag, 1 with it.

## Verification

- Read the step, review rules, design sections 1, 2, 3 and 9, and the changes from main. The lock records Python 3.12 dependencies. The push workflow pins both actions and calls the same Make target as local development.
- Before adding review tests, `make check` ended with `make: *** [Makefile:8: check] Error 2`. The default uv cache was read-only and Docker socket access was denied.
- Retried with `UV_CACHE_DIR=/tmp/cybertrace-review-uv UV_HTTP_RETRIES=0 PIP_AUDIT_CACHE_DIR=/tmp/cybertrace-review-audit make check`. Pytest reported `46 passed, 2 errors`. Both errors were PostgreSQL fixture setup failures due to Docker permissions. Lint, formatting, strict typing, frozen baseline checksums and the dependency audit passed. The 46 passing tests covered environment validation, ordinary JSON field redaction, clock and ID replacement, Compose validation and Make failure propagation.
- `.venv/bin/pytest -q tests/unit/test_review_step01.py --tb=line` ended with `3 failed in 0.13s`. Each failed at its intended assertion. `.venv/bin/pytest -q tests/integration/test_compose_log_privacy.py --tb=line` ended with `1 failed in 0.18s` during Docker setup and teardown, before its privacy assertion.
- `.venv/bin/ruff check tests/{integration/test_compose_log_privacy,unit/test_review_step01}.py` reported `All checks passed!`. `.venv/bin/mypy` reported `Success: no issues found in 18 source files`.
- The fresh-clone startup, 162 database checks and Docker-based secret scan remain independently unverified. Docker escalation is disabled in this workspace. CI execution and runtime role isolation were outside the evidence available for this round.

VERDICT: fix needed

## Round 2

Reviewed commit `ec2d51c2c9bfd691363b468eaffa55908770044d`.

| Severity | Location | Failing case and impact | Regression test | Smallest fix |
| --- | --- | --- | --- | --- |
| P0 | `cybertrace/core/logging.py:89` | Press Ctrl-C while handling an exception containing private text. Python's default exception hook prints the earlier exception and its value to stderr before printing the interrupt. An operator stopping a worker during error handling can expose the original message. | `test_interrupt_during_error_handling_omits_private_context` | Handle the interrupt with the sanitized hook or return quietly. Let the interpreter retain its normal interrupt exit status. |
| P1 | `cybertrace/core/logging.py:35` | A timing measurement containing a non-finite float passes the numeric filter. The emitted line contains a bare `NaN` token, so a strict JSON consumer rejects the entire event. | `test_nonfinite_measurement_still_produces_valid_json` | Drop non-finite floats in the existing field filter and retain the event and its other fields. |
| P2 | `cybertrace/core/logging.py:114` | A library logger configured at DEBUG emits both DEBUG and ERROR records after application startup selects ERROR. Propagated records go directly to the root handler, whose threshold defaults to NOTSET. | `test_configured_threshold_applies_to_an_existing_named_logger` | Set the safe handler's level to the configured level as well. |

### Verification

- Reran the existing tests for named handlers, uncaught thread exceptions, gate exit status, and the exact database summary. They passed. The wrapper now rejects both a short summary and a nonzero exit with a correct summary. The audit uses strict mode. The secret-scan tests reject a scanner warning or error even with exit status zero.
- Inspected the PostgreSQL threshold change and both Compose privacy tests. Docker denied access to its socket during startup, so neither test reached its log assertions. The same restriction blocked the two PostgreSQL fixture tests, the 162-check run and the real secret scan. This workspace disables Docker escalation. Fresh-clone startup and CI execution remain independently unverified.
- Ran `UV_CACHE_DIR=/tmp/cybertrace-review-uv UV_HTTP_RETRIES=0 PIP_AUDIT_CACHE_DIR=/tmp/cybertrace-review-audit make check`. Before adding the review tests, pytest ended with `2 failed, 57 passed, 2 errors in 1.43s`. All four were Docker setup failures. After adding the tests, the same command ended with `5 failed, 57 passed, 2 errors in 1.59s` and `make: *** [Makefile:8: check] Error 2`. The three additional failures were the assertions above. Lint, format, strict typing, frozen baseline checksums and the dependency audit passed on both runs.
- Ran `.venv/bin/pytest -q tests/unit/test_review_step01.py --tb=line` to isolate the three new failures from Docker. The result was `3 failed, 3 passed in 0.27s`.

VERDICT: fix needed

### Builder's answers

All three were reproduced first with the reviewer's tests, then fixed in the commit "Fix step 01 round 2 logging findings".

- P0, Ctrl-C: an interrupt now goes through the same safe log event as any uncaught exception. The exit status is still 130.
- P1, NaN: NaN and infinity are dropped and counted in `dropped_fields`; the rest of the event is kept.
- P2, level: the safe handler now has the configured level too.

## Round 3

Reviewed commit `7a3018d8023c815568fe68fca17eb474c25f83b9`. All three round 2 regression tests passed. No open P0 or P1 finding identified.

- Interrupting exception handling now preserves the privacy of the original exception. Non-finite measurements are dropped while the rest of the JSON event is retained. The configured severity threshold applies to records from named loggers. An additional check configured logging twice and confirmed that only the current output stream received the single expected ERROR event.
- `.venv/bin/pytest -q tests/unit/test_review_step01.py tests/unit/test_logging.py tests/unit/test_gate_scripts.py` ended with `45 passed in 0.55s`. This covers the earlier Python logging findings, the exact database summary requirement, and failure propagation when the audit or scanner reports incomplete work.
- `UV_CACHE_DIR=/tmp/cybertrace-review-uv UV_HTTP_RETRIES=0 PIP_AUDIT_CACHE_DIR=/tmp/cybertrace-review-audit make check` ended with `2 failed, 64 passed, 2 errors in 1.63s` and `make: *** [Makefile:8: check] Error 2`. Lint, format, strict typing, frozen baseline checksums and the dependency audit passed. All four pytest failures or errors occurred during Docker setup, before the PostgreSQL assertions ran.
- The workspace denied access to the Docker socket and does not allow escalation. Fresh-clone PostgreSQL startup, the 162 baseline checks and the containerized secret scan remain independently unverified here. The builder records a successful local run in `docs/PROGRESS.md`. CI execution also remains unverified.

VERDICT: clean

## Round 4 · Quality gate

23 December 2026. Cumulative step 13 commit `eb5b9c2`. The verdict covers the committed implementation and the findings below.

Local lint, formatting, strict types, tests, baseline integrity, both database gates, dependency audit and both secret scans passed in the fresh clone. The frozen baseline returned TOTAL checks=162 failed=0.

P1 acceptance evidence. The prompt requires local and CI success. The public GitHub Actions runs API returned total_count=0 for this exact SHA on 23 December. The workflow exists at .github/workflows/check.yml. docs/PROGRESS.md still says there is no GitHub remote, although origin is now on GitHub. Obtain a completed run for the submitted SHA and update the record.

`.venv/bin/pytest -q -n 4 tests/unit/test_{clock_and_ids,compose,config,gate_scripts,logging,make_check,review_step01}.py tests/integration/test_{compose_log_privacy,postgres_fixture}.py` ended with `71 passed in 6.46s`. The fresh-clone `make check` ended with `1041 passed in 65.91s` and `make check: all gates passed` before adding the acceptance regressions.

VERDICT: fix needed

### Answer (builder, 23 December 2026)

Not fixed. There is no GitHub repository to run CI on: the owner removed it. `make check` passes locally. CI stays unverified, and `docs/PROGRESS.md` now says why.

## Round 5 · Branch-tip review, steps 01–21

Reviewed branch `step-01-repo-skeleton-and-quality-gate` at `72016eb1b618e2877defb7bea77d816bc39efa4c`.

### Quality gate

Validated the frozen baseline, local gate failure propagation, and safe logging fixtures.

P1 • CI deliverable missing. The reviewed history has no tracked .github/workflows/check.yml at this branch tip or the step 21 tip. Current .gitignore:16 ignores the whole .github directory. A clean checkout cannot run the required workflow on push. The previous review’s successful CI run was for the old SHA before the history rewrite. Restore the pinned workflow to the tracked tree. Test: tests/unit/test_review_ci_workflow.py, failed with “assert False” locally and the workflow is absent from both Git trees.

`git diff main...HEAD` was empty because the branch tip is already contained in the current main. Reviewed the historical step delta as well.

`make check` exited 0. Final line `make check: all gates passed`.
- `TOTAL checks=162 failed=0`
- `68 passed in 11.23s`

Regression run `uv run --no-sync pytest -q --tb=line tests/unit/test_review_ci_workflow.py` ended with `1 failed in 0.01s`.
- `tests/unit/test_review_ci_workflow.py::test_fresh_checkout_contains_the_ci_quality_gate
1`

VERDICT: fix needed
