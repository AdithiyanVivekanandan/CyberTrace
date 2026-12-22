#!/usr/bin/env bash
# Runs the 162 baseline checks in a throwaway container. Needs only Docker. Fails unless all 162 ran.
set -eu
cd "$(dirname "$0")/.."
bash scripts/check_frozen.sh
docker build -q -t cybertrace-db-check -f docker/db-check.Dockerfile docker >/dev/null
bash scripts/require_162.sh docker run --rm --network none -v "$PWD/db/baseline:/db:ro" -v "$PWD/scripts:/scripts:ro" \
  cybertrace-db-check bash /scripts/db_check_inner.sh /db
