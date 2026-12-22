SHELL := /bin/bash
GATES := lint format types test frozen database audit secrets
.DEFAULT_GOAL := check
.PHONY: check sync up down fmt $(GATES)

# Runs every gate, four at a time, reports all failures, and fails if any gate failed.
check:
	@$(MAKE) --no-print-directory --keep-going --jobs=4 --output-sync=target $(GATES)
	@echo "make check: all gates passed"

sync:
	uv sync --locked --quiet

lint: sync
	uv run --no-sync ruff check .

format: sync
	uv run --no-sync ruff format --check .

types: sync
	uv run --no-sync mypy

test: sync
	uv run --no-sync pytest

frozen:
	bash scripts/check_frozen.sh

database:
	bash scripts/db_check.sh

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
