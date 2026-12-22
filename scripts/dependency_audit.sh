#!/usr/bin/env bash
# Fails if a locked dependency has a known vulnerability or could not be audited. Needs network access.
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
uv export --locked --quiet --no-emit-workspace --format requirements-txt --output-file "$work/requirements.txt"
uv run --no-sync pip-audit --strict --requirement "$work/requirements.txt" --require-hashes --disable-pip --timeout 20 --progress-spinner off
