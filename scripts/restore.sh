#!/usr/bin/env bash
# Restore a backup into a PostgreSQL 16 server that has neither database yet.
# Usage: scripts/restore.sh <postgres container> <backup folder>
set -euo pipefail
container=${1:?postgres container}
backup=${2:?backup folder}
(cd "$backup" && sha256sum --check --quiet SHA256SUMS)
psql() { docker exec -i "$container" psql -U postgres -v ON_ERROR_STOP=1 -At "$@"; }
present=$(psql -c "SELECT count(*) FROM pg_database WHERE datname IN ('case_db', 'evidence_db')")
if [ "$present" != 0 ]; then
  echo "Refusing: this server already has case_db or evidence_db. Restore into a new server." >&2
  exit 1
fi
# The role postgres exists already, so this one step may report an error and go on. A role that is
# really missing stops pg_restore below.
docker exec -i "$container" psql -U postgres -q < "$backup/globals.sql" > /dev/null
for database in evidence_db case_db; do
  docker exec -i "$container" pg_restore -U postgres --create --exit-on-error -d postgres \
    < "$backup/$database.dump"
done
# A message that was waiting at backup time may have been sent since. Never send it twice.
psql -d case_db -c "UPDATE chat.dispatches SET status = 'CANCELED' WHERE status = 'QUEUED'"
# The same for a reply that was allowed and not yet queued. A person can ask for a new one.
psql -d case_db -c "UPDATE chat.proposals SET status = 'STALE' WHERE status = 'ALLOWED'"
echo "Restored. Verify the evidence before starting any process."
