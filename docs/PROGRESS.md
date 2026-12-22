# Progress

Current step: 01, round 1 and 2 findings fixed, waiting for re-review. Next: 02. Update this file at the end of every step.

| Step | State | Tests that prove it | Known gaps |
| --- | --- | --- | --- |
| Baseline database (revision 3) | Tested | 162 checks, `bash scripts/db_check.sh` | App-level tests IT1 to IT17 not run yet |
| 01 Repo skeleton and quality gate | Round 1 and 2 findings fixed, not re-reviewed | `make check`: 68 tests, 162 database checks, lint, types, dependency audit, secret scan | See below |

## Step 01

Tested
- Settings: missing or blank values stop start-up, and the error names settings, never values.
- Logs: a token, a password and message text are removed from messages, arguments, extra fields and exceptions. Named loggers, threads, cleanup errors, warnings and Ctrl-C use the same format and level.
- PostgreSQL's log holds slow queries without values, and no ordinary errors.
- The database, audit and secret gates fail when a tool exits 0 without finishing its work.
- `make check` fails when any one gate fails (`tests/unit/test_make_check.py`, with stub tools). Each real tool was also broken once by hand in a disposable clone.
- A fresh clone ran `make up` and `make check` on the build machine.

Not tested
- CI has never run. There is no GitHub remote yet.
- The test server is used only as superuser, so nothing here proves isolation. Runtime logins arrive in step 02.
- A log handler that a library adds after `configure_logging()` still writes raw text. Step 05 must check this for uvicorn.
- PostgreSQL still logs FATAL messages, such as a failed login with its user name.
