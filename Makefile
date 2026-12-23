SHELL := /bin/bash
GATES := lint format types test frozen database database-migrated audit secrets
.DEFAULT_GOAL := check
.PHONY: check sync chromium up down migrate logins api mock openapi gateway benchmark capture intake browser shops relay worker dispatcher reconciler seal verify backup restore demo drills soak evaluate evaluate-judge transcripts check-agents fmt $(GATES)

# Runs every gate, four at a time, reports all failures, and fails if any gate failed.
check:
	@$(MAKE) --no-print-directory --keep-going --jobs=4 --output-sync=target $(GATES)
	@echo "make check: all gates passed"

sync:
	uv sync --locked --quiet

# The browser for website visits and their tests. It downloads only when it is missing.
chromium: sync
	uv run --no-sync playwright install chromium

lint: sync
	uv run --no-sync ruff check .

format: sync
	uv run --no-sync ruff format --check .

types: sync
	uv run --no-sync mypy

test: chromium
	uv run --no-sync pytest --numprocesses=4

frozen:
	bash scripts/check_frozen.sh

database:
	bash scripts/db_check.sh

database-migrated: sync
	bash scripts/db_check_migrated.sh

audit: sync
	bash scripts/dependency_audit.sh

secrets:
	bash scripts/secret_scan.sh

fmt: sync
	uv run --no-sync ruff check --fix .
	uv run --no-sync ruff format .

up:
	docker compose up --detach --wait --wait-timeout 90

down:
	docker compose down

# Builds or upgrades both databases of `make up` and sets up the logins. Safe to repeat.
migrate: sync
	uv run --no-sync --env-file .env python -m cybertrace.db.migrate

# Runs the API against the databases of `make up`.
api: sync
	uv run --no-sync --env-file .env python -m cybertrace.api

# Runs the mock API for the frontend on port 8001. It needs no database.
mock: sync
	uv run --no-sync python -m cybertrace.mock

# Writes openapi.json again after an API change. `make test` fails if it is out of date.
openapi: sync
	uv run --no-sync python -m cybertrace.api.openapi

# Runs the public webhook address for platforms. Without one, use python -m cybertrace.capture.poll.
capture: sync
	uv run --no-sync --env-file .env python -m cybertrace.capture

# Takes uploads from the API and fetches approved pages for the worker. Never make it public.
intake: sync
	uv run --no-sync --env-file .env python -m cybertrace.capture.intake

# Visits websites when the dispatcher asks.
browser: chromium
	uv run --no-sync --env-file .env python -m cybertrace.browser

# Two demo shops on ports 8010 and 8011. Add ARGS=--changed for the changed layouts.
shops: sync
	uv run --no-sync python -m cybertrace.shops $(ARGS)

# Copies captured events to case_db and starts their jobs. More than one may run.
relay: sync
	uv run --no-sync --env-file .env python -m cybertrace.relay

# Runs agent jobs. More than one may run.
worker: sync
	uv run --no-sync --env-file .env python -m cybertrace.worker

# Sends allowed replies. Nothing else sends anything outside.
dispatcher: sync
	uv run --no-sync --env-file .env python -m cybertrace.dispatcher

# Marks abandoned sends UNKNOWN and ends expired engagements.
reconciler: sync
	uv run --no-sync --env-file .env python -m cybertrace.reconciler

# Seals new evidence and keeps the checkpoint current. More than one may run.
seal: sync
	uv run --no-sync --env-file .env python -m cybertrace.seal

# Recomputes the evidence chain and compares it with the checkpoint. Fails on any problem.
verify: sync
	uv run --no-sync --env-file .env python -m cybertrace.seal verify

# Backs up both databases of `make up`. Set TO to a folder on another disk.
backup:
	@set -a; . ./.env; set +a; scripts/backup.sh "$$(docker compose ps -q postgres)" "$(TO)" "$$CYBERTRACE_CHECKPOINT_DIR/checkpoint.json"

# Restores a backup folder FROM into a new, empty server started by `make up`.
restore:
	scripts/restore.sh "$$(docker compose ps -q postgres)" "$(FROM)"

# The six organizer demonstrations with simulated platforms. Needs Docker.
demo: chromium
	uv run --no-sync python -m tests.drills.demo $(ARGS)

# Kills processes, stops PostgreSQL, fills the disk and drops the network, then checks the data.
drills: chromium
	uv run --no-sync python -m tests.drills.failures

# Steady load for MINUTES, then checks for loss, duplicates, stuck jobs and growth.
soak: chromium
	uv run --no-sync python -m tests.drills.soak --minutes $(or $(MINUTES),120)

# Prints the accuracy of extraction and of the safety filter on the labelled fixtures.
evaluate: sync
	uv run --no-sync python -m cybertrace.agents.evaluate

# Scores the second check of drafts with the local model. It needs `ollama serve`.
evaluate-judge: sync
	uv run --no-sync --env-file .env python -m cybertrace.agents.evaluate --judge

# Records the conversation agent's answers in docs/transcripts. It needs `ollama serve`.
transcripts: sync
	uv run --no-sync --env-file .env python -m cybertrace.agents.transcripts

# Runs every agent, stand-in or plugged in, on its contract fixtures.
check-agents: sync
	uv run --no-sync --env-file .env python -m cybertrace.agents.check

# Runs the shared model gateway. It needs a model server such as `ollama serve`.
gateway: sync
	uv run --no-sync --env-file .env python -m cybertrace.gateway

# Measures the local model and writes the result to docs/benchmarks.
benchmark: sync
	uv run --no-sync python -m cybertrace.gateway.benchmark

# Prints every runtime login with its roles, from a throwaway server, and checks them.
logins: sync
	uv run --no-sync pytest --quiet tests/integration/test_logins.py -k expected_access
