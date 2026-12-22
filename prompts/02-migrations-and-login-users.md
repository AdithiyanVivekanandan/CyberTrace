# Step 02: Migrations and login users

Risk: critical. Planned dates: 23 to 24 Dec. Branch: `step-02-migrations-and-login-users`

**Read first:** 02 sections 2, 6, 9; 01 section 5; db/baseline/README.md. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
Two Alembic trees create both databases from the tested SQL, and every process has its own limited login.

## Build
- `migrations/evidence` and `migrations/case`. Revision one of each applies the matching file in `db/baseline/` byte for byte.
- A bootstrap that creates one login user per process per database from environment passwords, each in exactly one `ct_*` role, following the process table in 02 section 2. No runtime login is a superuser or has BYPASSRLS.
- Per-role `statement_timeout`, plus `idle_in_transaction_session_timeout`.
- `db/`: engines and pools per process and role, with the sizes in section 6, and transaction helpers for a user context, a case context and a service context.
- Extend the database checks to run the baseline tests against databases built by Alembic, not only by the raw files.

## Known traps
- The baseline files contain their own BEGIN and COMMIT, plus `::` casts and `%` signs. Alembic's transaction and SQLAlchemy `text()` will break on them. Run them through the raw psycopg cursor with no parameters, outside Alembic's transaction, and make sure a failed run cannot leave the version table saying it succeeded.
- PostgreSQL roles belong to the whole server, not one database. Running either tree twice, or in either order, must work.
- There is no downgrade for revision one. Say so clearly instead of writing a fake one.

## Done when
- Both trees apply to an empty server in either order, and the 162 checks pass on the result.
- A schema dump of the Alembic databases equals a dump made from the raw files, ignoring the version table.
- A test lists every runtime login with its roles and fails if one has more than it should.
- IT13: many concurrent requests for two users and two cases through one small real pool never see each other's rows, including after errors and cancelled requests.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Read the role table that the test prints. Each process should have only what the design lists.
