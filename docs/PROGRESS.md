# Progress

Current step: 01, built and waiting for review. Next: 02. Update this file at the end of every step.

| Step | State | Tests that prove it | Known gaps |
| --- | --- | --- | --- |
| Baseline database (revision 3) | Tested | 162 checks, `bash scripts/db_check.sh` | App-level tests IT1 to IT17 not run yet |
| 01 Repo skeleton and quality gate | Built, not reviewed | `make check`: 48 tests, 162 database checks, lint, types, dependency audit, secret scan | See below |

## Step 01

Tested
- Settings: missing or blank values stop start-up, and the error names settings, never values.
- Logs: a token, a password and message text are removed from messages, arguments, extra fields and exceptions.
- `make check` fails when any one gate fails (`tests/unit/test_make_check.py`, with stub tools). Each real tool was also broken once by hand in a disposable clone.
- A fresh clone ran `make up` and `make check` on the build machine. By hand: PostgreSQL's log did not hold a planted parameter, row detail or literal.

Not tested
- CI has never run. There is no GitHub remote yet.
- The test server is used only as superuser, so nothing here proves isolation. Runtime logins arrive in step 02.
- PostgreSQL can still quote a bad value in the main line of an error, such as `invalid input syntax for type integer: "..."`. Validate input before it reaches SQL.
- Uncaught exceptions in extra threads bypass the safe log format. No code starts threads yet.
