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
