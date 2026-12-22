# Step 01: Repo skeleton and quality gate

Risk: normal. Planned dates: 23 Dec. Branch: `step-01-repo-skeleton-and-quality-gate`

**Read first:** 02-fastapi-design.md sections 1, 2, 3, 9. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
A fresh clone starts PostgreSQL and passes one command, `make check`, locally and in CI.

## Build
- `pyproject.toml` with uv and a committed lock file, Python 3.12, the package layout from section 3 (empty packages only where a later step needs them).
- `compose.yaml` with `postgres:16`, bound to 127.0.0.1, named volume, health check, `POSTGRES_INITDB_ARGS=--encoding=UTF8 --locale=C.UTF-8`, passwords from `.env`. Write `.env.example` with blank values and one line on each.
- `Makefile`: `check` runs ruff, ruff format check, mypy strict, pytest, `scripts/check_frozen.sh`, `scripts/db_check.sh`, a dependency audit and a secret scan. Also `up`, `down`, `test`, `fmt`.
- A test fixture that gives each test run its own fresh PostgreSQL 16.
- CI (GitHub Actions) that runs `make check` on every push, with actions pinned to a commit.
- `core/`: settings from environment variables, structured JSON logging with a filter that drops message text and secrets, a clock and an ID helper that tests can replace.

## Known traps
- A missing required setting must stop start-up with a clear message that does not print other values.
- `make check` must fail if any tool fails. Prove it by breaking each one once, then restore.

## Done when
- `make check` passes from a fresh clone, and the database part prints `TOTAL checks=162 failed=0`.
- A test proves the log filter removes a token, a password and message text.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Clone the repo into a second folder, copy `.env.example` to `.env`, fill it, run `make up` then `make check`.
