#!/usr/bin/env bash
# Runs the 162 baseline checks in a throwaway container. Needs only Docker. Fails unless all 162 ran.
set -eu -o pipefail
cd "$(dirname "$0")/.."
bash scripts/check_frozen.sh
docker build -q -t cybertrace-db-check -f docker/db-check.Dockerfile docker >/dev/null
expected="TOTAL checks=162 failed=0"
output=$(mktemp)
trap 'rm -f "$output"' EXIT
docker run --rm --network none -v "$PWD/db/baseline:/db:ro" -v "$PWD/scripts:/scripts:ro" cybertrace-db-check bash /scripts/db_check_inner.sh /db | tee "$output"
if [ "$(tail -n 1 "$output")" != "$expected" ]; then
  echo "database checks did not end with: $expected" >&2
  exit 1
fi
