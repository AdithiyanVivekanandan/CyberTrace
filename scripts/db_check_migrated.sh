#!/usr/bin/env bash
# Runs the 162 baseline checks on databases built by Alembic, once for each order of the two trees.
# The runner and its tests are the frozen ones. Only its two "apply" files are replaced by empty
# ones, because Alembic has already applied the real files.
set -eu -o pipefail
cd "$(dirname "$0")/.."

check_order() (
  container=$(docker run --detach --init --label cybertrace.purpose=test --publish 127.0.0.1::5432 \
    --env POSTGRES_PASSWORD -v "$PWD/db/baseline/tests:/tests:ro" -v "$PWD/scripts:/scripts:ro" \
    cybertrace-db-check sleep infinity)
  trap 'docker rm --force --volumes "$container" >/dev/null' EXIT
  docker exec "$container" bash /scripts/db_check_migrated_inner.sh start
  address=$(docker port "$container" 5432/tcp)
  export CYBERTRACE_EVIDENCE_DB_HOST=127.0.0.1 CYBERTRACE_CASE_DB_HOST=127.0.0.1
  export CYBERTRACE_EVIDENCE_DB_PORT=${address##*:} CYBERTRACE_CASE_DB_PORT=${address##*:}
  for tree in "$@"; do uv run --no-sync alembic -n "$tree" upgrade head; done
  bash scripts/require_162.sh docker exec "$container" bash /scripts/db_check_migrated_inner.sh check
)

docker build -q -t cybertrace-db-check -f docker/db-check.Dockerfile docker >/dev/null
POSTGRES_PASSWORD=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
export POSTGRES_PASSWORD
logs=$(mktemp -d)
trap 'rm -rf "$logs"' EXIT
check_order evidence case >"$logs/evidence_first" 2>&1 & first=$!
check_order case evidence >"$logs/case_first" 2>&1 & second=$!
failed=0
wait "$first" || failed=1
wait "$second" || failed=1
for order in evidence_first case_first; do
  echo "== Alembic, $order"
  cat "$logs/$order"
done
exit "$failed"
