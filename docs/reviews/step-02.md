# Step 02 review

Round 1 · Reviewed commit `f475f428a4e736bd78781bb2fc24107291b2f785`

## Findings

| Severity | Location | Failing case and impact | Regression test | Smallest fix |
| --- | --- | --- | --- | --- |
| P0 | `cybertrace/db/migrate.py:76` | On a fresh deployment, the evidence logins already exist when the case database is created. The new database accepts public connections while its baseline commits. Bootstrap removes public CONNECT in a later transaction. If migration stops between those commits, the database remains open to the wrong logins. Even a successful revoke leaves previously admitted sessions connected. This matters because the relay role carries privileges in both databases. | `test_case_database_is_private_before_baseline_installation` checks the catalog at the boundary between database creation and schema installation. | Create the database with connections disabled. From the maintenance database, revoke public access before enabling connections. Make this initialization safe to resume after interruption. |
| P1 | `cybertrace/db/bootstrap.py:16` | On an existing installation, an explicit CONNECT grant to a login from the other database survives every successful bootstrap. Revoking from PUBLIC leaves that individual ACL entry intact. The existing access test starts with fresh databases and misses this rerun case. | `test_rebootstrap_checks_explicit_database_connect_grants` checks whether bootstrap corrects or reports an obsolete grant, using catalog inspection. | Before reporting success, check the effective CONNECT privileges of managed logins in each application database. Remove obsolete direct grants or fail with the affected login and database. |
| P1 | `cybertrace/db/engines.py:21` | If PostgreSQL rejects a bound string during conversion, its primary diagnostic can quote the string. SQLAlchemy's `hide_parameters=True` hides the parameter list but preserves that diagnostic in the exception text. A caller displaying the error can disclose input. The existing division-by-zero test exercises a diagnostic that never contained its input. | `test_database_diagnostic_omits_bound_input` checks an integer conversion through the API pool. A separate local formatting check confirmed that SQLAlchemy retains the supplied driver diagnostic with parameter hiding enabled. | At the transaction boundary, provide safe error text from the error class and SQLSTATE. Preserve the SQLSTATE for callers and suppress the original exception chain from ordinary traceback output. |
| P2 | `alembic.ini:3` and `alembic.ini:7` | In either configured tree, the standard Alembic revision command fails with `FileNotFoundError` for `script.py.mako`. Both baselines have revision files, but neither tree can generate its successor. | `test_tree_can_generate_a_successor` failed independently for evidence and case in temporary copies. | Add the Alembic revision template to each script location. |
| P2 | `cybertrace/db/migrate.py:75` and `cybertrace/db/alembic_env.py:26` | A migration waiting behind a stalled lock holder has no acquisition deadline with the default server settings. The five-second connection timeout ends once the connection opens. | Source inspection. The concurrency test covers successful handoff. | Set a finite migration lock timeout on both lock-acquiring connections and report lock contention to the operator. |

## Verification

- Reviewed the two baseline revision files, the raw psycopg execution path, version recording, login and pool definitions, both orders of the migrated database gate, and the transaction helpers. The helpers bind both context values with transaction-local scope. The IT13 test uses runtime API credentials and checks visible rows after errors and cancellation. The dump-comparison and role-matrix tests use expectations independent of the implementation.
- Ran `UV_CACHE_DIR=/tmp/cybertrace-review-uv UV_HTTP_RETRIES=0 PIP_AUDIT_CACHE_DIR=/tmp/cybertrace-review-audit make check` on the reviewed commit. Pytest ended with `3 failed, 68 passed, 32 errors in 1.44s`. Docker socket access was denied. This workspace disables escalation. I could not independently verify either migration order, the 162 raw or migrated checks, the login matrix, IT13, or the containerized secret scan.
- Ran `.venv/bin/pytest -q tests/unit/test_review_step02.py --tb=line`. It ended with `2 failed in 0.02s`. Both invocations reached Alembic's revision generator and failed on the missing template.
- Reran the same `make check` command with the review tests. Pytest ended with `7 failed, 68 passed, 33 errors in 1.57s` and Make ended with `make: *** [Makefile:8: check] Error 2`. The three new PostgreSQL tests stopped at Docker setup before their assertions. The database privilege findings are based on the SQL and commit order. Lint, formatting, strict typing, frozen baseline checksums and the dependency audit passed.

VERDICT: fix needed

### Builder's answers

All five were reproduced first: four with the reviewer's tests, the lock deadline by reading the code and then with a held lock. None of the reviewer's tests were changed.

- P0, public window: fixed. A database is created with connections disabled, and public access is revoked before they are enabled. A half-created database is completed by the next run. Sessions that lose access are ended.
- P1, old grants: fixed. A rerun revokes direct grants of logins that belong to the other database, then checks effective access and fails, naming the login and database, if any remains (for example through a group role).
- P1, error text: fixed at the pool instead of the transaction helper, so it also covers evidence_db and any statement outside the helpers. The wrapper and the original exception keep their type, SQLSTATE and constraint name, and lose their text. The traceback is therefore safe too.
- P2, template: added to both trees. A generated revision refuses to run until its SQL is written.
- P2, lock deadline: 60 seconds on both locks, with a message for the operator. It also limits statements blocked by the running application.

## Round 2

Reviewed commit `8b39e36b3577723067240ec05ea69bfa7488854e`.

| Severity | Location | Failing case and impact | Regression test | Smallest fix |
| --- | --- | --- | --- | --- |
| P0 | `cybertrace/db/bootstrap.py:29`, `cybertrace/db/migrate.py:95` | A restored evidence database can already grant CONNECT to the shared relay group before the case logins exist. The evidence access check examines only existing logins. Bootstrap subsequently creates the case relay and grants it group membership, which also gives it effective CONNECT on the evidence database. The migration can report success with the two relay identities no longer isolated. | `test_new_case_logins_are_checked_against_existing_evidence_grants` inspects catalog privileges on a disposable server. Source inspection finding. Docker blocked the assertion. | Check effective access on both databases after group membership is established and before newly created logins can authenticate. One option is to stage new roles as NOLOGIN and enable them after validation. |
| P1 | `cybertrace/db/engines.py:40` | The error handler replaces the printable exception arguments. SQLAlchemy still retains the rejected input in `DBAPIError.params`, and psycopg retains the server message in `orig.diag.message_primary`. A structured error reporter can therefore include private input even when the formatted traceback looks clean. | `test_reportable_database_error_fields_omit_bound_input` exercises the pool boundary. A separate local check using the installed exception classes and the actual filter confirmed that both fields retain a synthetic marker. | Expose a sanitized exception carrying only the permitted metadata, including SQLSTATE. Keep raw bind parameters, driver diagnostics and chained diagnostics out of the reportable error. |
| P2 | `cybertrace/db/alembic_env.py:45`, `cybertrace/db/baseline.py:34` | The advisory lock has a deadline. Revision one executes its SQL on a second PostgreSQL session, which does not inherit that deadline. Baseline DDL blocked on another session can therefore wait indefinitely with default server settings. | Source inspection. The lock test holds an advisory lock, so it does not cover contention on the raw DDL session. | Apply the same lock timeout when opening the raw baseline connection. |

### Verification

- Both Alembic trees generated a successor in temporary directories. `.venv/bin/pytest -q tests/unit/test_review_step02.py` ended with `2 passed in 0.02s`.
- Inspected database creation, ACL cleanup and the two advisory-lock sites. New databases disable connections at creation and revoke public privileges before admitting connections. Bootstrap removes direct grants for existing managed logins that belong elsewhere. Both advisory-lock calls set a finite timeout.
- Exercised `remove_error_text` locally with real SQLAlchemy and psycopg exception objects and a synthetic conversion diagnostic. The marker was absent from `str(error)` and present in both structured fields. This check used no database or case data.
- Ran `UV_CACHE_DIR=/tmp/cybertrace-review-uv UV_HTTP_RETRIES=0 PIP_AUDIT_CACHE_DIR=/tmp/cybertrace-review-audit make check`. On the reviewed commit pytest ended with `6 failed, 70 passed, 38 errors in 1.56s`. With the new regression cases it ended with `7 failed, 70 passed, 39 errors in 1.56s` and `make: *** [Makefile:8: check] Error 2`. Docker socket access was denied and this workspace disables escalation. Both new PostgreSQL tests stopped during setup. The live privilege checks, IT13, the raw and migrated 162-check runs, and the containerized secret scan remain independently unverified.
- Lint, formatting, strict typing, baseline checksums and the dependency audit passed. After tightening the catalog assertion, `.venv/bin/ruff check tests/integration/test_review_step02.py` reported `All checks passed!`, `.venv/bin/ruff format --check tests/integration/test_review_step02.py` reported `1 file already formatted`, and `.venv/bin/mypy` reported `Success: no issues found in 37 source files`.

VERDICT: fix needed

### Builder's answers

All three are real. The first two were reproduced with the reviewer's tests, unchanged. The third was reproduced with a new test that holds a conflicting schema open in another session.

- P0, inherited access: fixed. Both databases are now built and closed to the public first. Then each login transaction checks every login against both databases before it commits, so a new login that fails the check never exists. If a login already existed and an indirect grant is added later, the run fails and names it, but the grant stays until a person revokes it.
- P1, structured fields: fixed. The original psycopg error is cleaned in place, because the raised error stays chained to it. Only its type, SQLSTATE and constraint name remain; `params`, the server result and every other diagnostic field are gone. This sets a private psycopg attribute, so the tests check every public field and the whole chain.
- P2, raw connection: fixed. The lock timeout is now a connection option on every migration connection, including the raw baseline one and the login setup.
- Found while fixing P1: text with a broken emoji (a lone surrogate) cannot be sent, and Python's `UnicodeEncodeError` keeps the whole text in its `object` field. That field is now emptied too.

Not covered: an error reporter that records local variables would still see the input in the calling code. Do not enable that option.

## Round 3

Reviewed commit `d8c74c8d811a3485d0210f4c5d901d328937ffd7`.

**P1 — A committed access revocation can leave an existing session connected.** At `cybertrace/db/bootstrap.py:22`, the evidence bootstrap checks and revokes obsolete grants on both application databases. At line 25 it terminates sessions only in the current database. If the run stops after the evidence phase, a login whose case-database CONNECT grant was just revoked can keep using its existing case session. PostgreSQL checks CONNECT when admitting a connection. A clean run can hide the issue because the later case phase performs another cleanup.

- **Regression test.** `test_committed_cross_database_revocation_closes_idle_session` opens an authorized idle fixture session, runs the evidence phase, and checks the committed privilege and backend PID from the administrative catalog. It reads no case data. This finding follows from the SQL and commit order. Docker blocked independent runtime confirmation.
- **Smallest fix.** After each successful privilege check, terminate sessions for the managed login/database pairs that lost access across both databases on that server. Make cleanup repeatable after interruption.

**Previous findings.** Both databases are now checked inside the transaction establishing new role memberships. The error filter clears SQLAlchemy parameters and replaces psycopg's retained diagnostic fields. The migration engine now supplies the lock timeout as a connection option, including for the raw baseline connection. Both Alembic successor-generation tests passed.

**Verification.** Ran `UV_CACHE_DIR=/tmp/cybertrace-review-uv UV_HTTP_RETRIES=0 PIP_AUDIT_CACHE_DIR=/tmp/cybertrace-review-audit make check`. Pytest ended with `7 failed, 70 passed, 43 errors in 1.64s`, and Make ended with `make: *** [Makefile:8: check] Error 2`. Docker socket access was denied and escalation is disabled. The PostgreSQL integration tests, IT13, raw and migrated 162-check runs, and containerized secret scan remain independently unverified. DNS failure also blocked the dependency audit. Lint, formatting, strict typing and frozen baseline checksums passed.

After adding the regression test, `.venv/bin/ruff check tests/integration/test_review_step02.py` reported `All checks passed!` and `.venv/bin/mypy` reported `Success: no issues found in 37 source files`. The focused command `.venv/bin/pytest -q tests/unit/test_review_step02.py tests/integration/test_review_step02.py::test_committed_cross_database_revocation_closes_idle_session --tb=line` ended with `1 failed, 2 passed in 0.09s`. The new test stopped at Docker startup before its assertions.

VERDICT: fix needed

### Builder's answers

- P1, open sessions: reproduced with the reviewer's test, then fixed. After each login transaction, sessions without the right to connect are ended in both databases on that server. It does not depend on what the current run revoked, so a repeated run finishes an interrupted cleanup.

## Round 4

Reviewed commit `1c3ae76`. No open P0 or P1 identified. The post-commit cleanup now checks sessions in both managed databases and tests each session’s effective CONNECT privilege. That fixes the database-selection mismatch from round 3. The regression test was collected but stopped at Docker setup.

Ran `UV_CACHE_DIR="$d/cache" UV_OFFLINE=true UV_LINK_MODE=copy make check` in an isolated checkout of this branch, with `d` set to the temporary review directory. Pytest reported `8 failed, 70 passed, 43 errors`. Make exited with `make: *** [Makefile:8: check] Error 2`. Docker socket access was denied and workspace escalation is disabled. Live PostgreSQL assertions, the baseline gates and the containerized secret scan remain independently unverified. The dependency audit reported no known vulnerabilities.

VERDICT: clean

## Round 5 · Migrations and logins

23 December 2026. Cumulative step 13 commit `eb5b9c2`. The verdict covers the committed implementation and the findings below.

Tested both migration orders, raw-schema equivalence at baseline, failed migrations, runtime-login grants and IT13 concurrent pool reuse after errors and cancellation. Both migrated orders produced TOTAL checks=162 failed=0 and LATER REVISIONS checks=109 failed=0.

The database exercise uses two databases on one PostgreSQL 16 server. A separate-host deployment was outside this run.

`.venv/bin/pytest -q -n 4 tests/integration/test_{logins,migrations,review_step02,transactions}.py tests/unit/test_review_step02.py` ended with `50 passed in 15.00s`. The fresh-clone `make check` ended with `1041 passed in 65.91s` and `make check: all gates passed` before adding the acceptance regressions.

VERDICT: clean

## Round 6 · Branch-tip review, steps 01–21

Reviewed branch `step-02-migrations-and-login-users` at `c191f7608f2c9e8a41e4674148ba133355c12542`.

### Migrations and logins

Checked schema dumps against the baseline, both migration orders, one runtime role per login, and IT13 cancelled/error request reuse.

The IT13 fixture uses two databases on one server. The separately hosted topology has no equivalent run in this review.

`git diff main...HEAD` was empty because the branch tip is already contained in the current main. Reviewed the historical step delta as well.

`make check` exited 0. Final line `make check: all gates passed`.
- `TOTAL checks=162 failed=0`
- `121 passed in 19.47s`

VERDICT: clean
