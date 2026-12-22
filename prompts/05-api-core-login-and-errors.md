# Step 05: API core, login and errors

Risk: critical. Planned dates: 26 to 27 Dec. Branch: `step-05-api-core-login-and-errors`

**Read first:** 02 sections 3, 4, 6; 01 sections 5, 14. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
A FastAPI app where every request is authenticated, runs in one correctly scoped transaction, and returns one error shape.

## Build
- App factory, health and readiness endpoints, request IDs, body size limit, security headers, strict CORS from settings.
- Login, logout and `/me`. Argon2id hashes, server-side sessions with idle and absolute expiry, a new session ID at login, HTTP-only Secure SameSite cookie, an Origin check on every request that changes something.
- The transaction dependency from section 4, the idempotency helper, and the SQLSTATE mapping from 01 section 14.
- An admin command line tool to create a tenant and users with the migration login. Passwords are typed, never passed as arguments.

## Known traps
- Login must take the same time and give the same answer for an unknown email, a wrong password and a disabled user. Limit attempts per account and per address, stored in PostgreSQL.
- An idempotent command that crashes halfway must be safely repeatable. Two identical requests at the same moment must run once.
- A dependency that commits after the response is sent can report success for a failed commit. Commit first, then respond.
- A live update stream must not hold a database connection while idle.

## Done when
- Tests cover expired, revoked and forged sessions, a user disabled mid-session, cross-site requests, both idempotency cases and each SQLSTATE.
- No error response contains SQL, a stack trace or a table name.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Log in with curl, log out, and confirm the old cookie is refused.
