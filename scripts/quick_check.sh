#!/usr/bin/env bash
# Fast lint and type check, run by Claude Code each time it tries to finish. Skips until step 01 has created the project.
set -u
cd "$(dirname "$0")/.."
[ -f pyproject.toml ] && [ -d .venv ] && command -v uv >/dev/null || exit 0
uv run ruff check . && uv run mypy
