#!/usr/bin/env bash
# Runs inside the container of db_check_migrated.sh. Usage: db_check_migrated_inner.sh start|baseline|later
set -eu
export PATH=/usr/lib/postgresql/16/bin:$PATH
work=/tmp/migrated
control="pg_ctl -D $work/data -w -l $work/log -o '-k $work -c listen_addresses=* -p 5432'"
sql() { psql -h "$work" -U postgres -X -q -v ON_ERROR_STOP=1 "$@"; }

case "$1" in
  start)
    mkdir "$work"
    initdb -D "$work/data" -U postgres -A trust --encoding=UTF8 --locale=C.UTF-8 \
      --pwfile=<(printf '%s' "$POSTGRES_PASSWORD") >/dev/null
    # The runner uses the socket. Alembic comes from the host and must give the password.
    echo "host all all all scram-sha-256" >>"$work/data/pg_hba.conf"
    eval "$control start" >/dev/null
    sql -c "CREATE DATABASE evidence_db" -c "CREATE DATABASE case_db"
    ;;
  baseline)
    sql -c "ALTER DATABASE evidence_db RENAME TO evidence_test" -c "ALTER DATABASE case_db RENAME TO case_test"
    mkdir "$work/baseline"
    cp -r /tests "$work/baseline/tests"
    for file in 001_evidence_db.sql 002_case_db.sql; do echo "SELECT 1;" >"$work/baseline/$file"; done
    PGRESTART_CMD="$control restart -m fast >/dev/null" bash "$work/baseline/tests/run_all.sh" "$work" 5432
    ;;
  later)
    # Each file stops at its first failure, so psql's exit status decides. Passes are counted.
    for file in /later/*.sql; do
      name=$(basename "$file" .sql)
      sql -d "${name##*_}_test" -f "$file" >"$work/$name.log" 2>&1 || { cat "$work/$name.log"; exit 1; }
    done
    echo "LATER REVISIONS checks=$(cat "$work"/*_evidence.log "$work"/*_case.log | grep -c 'PASS |') failed=0"
    ;;
esac
