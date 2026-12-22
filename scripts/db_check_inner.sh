#!/usr/bin/env bash
# Starts a throwaway PostgreSQL 16 cluster and runs the baseline checks. Must run as a non-root user.
# Usage: db_check_inner.sh <folder that contains tests/run_all.sh>
set -eu
src=$(cd "$1" && pwd)
export PATH=/usr/lib/postgresql/16/bin:$PATH
work=$(mktemp -d)
trap 'pg_ctl -D "$work/data" -m immediate stop >/dev/null 2>&1 || true; rm -rf "$work"' EXIT
initdb -D "$work/data" -U postgres -A trust --encoding=UTF8 --locale=C.UTF-8 >/dev/null
start="pg_ctl -D $work/data -w -l $work/log -o '-k $work -c listen_addresses= -p 5499'"
eval "$start start" >/dev/null
PGRESTART_CMD="$start restart -m fast >/dev/null" bash "$src/tests/run_all.sh" "$work" 5499
