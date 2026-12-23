#!/usr/bin/env bash
# Back up both databases and the checkpoint into a new folder under <backup root>.
# Usage: scripts/backup.sh <postgres container> <backup root> <checkpoint file>
# The folder holds password hashes and evidence: keep it private, on another disk.
set -euo pipefail
container=${1:?postgres container}
root=${2:?backup root}
checkpoint=${3:?checkpoint file}
umask 077
target="$root/$(date -u +%Y%m%dT%H%M%S.%NZ)"
work="$target.partial"
mkdir -p "$work"
# The order matters. The checkpoint first, so that every entry it names is in the dump.
# case_db before evidence_db, so that evidence_db is never the older one: the relay can copy an
# event again, but it cannot bring back evidence.
# There is none until something was sealed. A sealed backup without one fails verification.
[ ! -f "$checkpoint" ] || cp "$checkpoint" "$work/checkpoint.json"
docker exec "$container" pg_dumpall -U postgres --globals-only > "$work/globals.sql"
docker exec "$container" pg_dump -U postgres --format=custom case_db > "$work/case_db.dump"
docker exec "$container" pg_dump -U postgres --format=custom evidence_db > "$work/evidence_db.dump"
(cd "$work" && sha256sum -- * > ../"${target##*/}".sums && mv ../"${target##*/}".sums SHA256SUMS)
mv "$work" "$target"
echo "$target"
