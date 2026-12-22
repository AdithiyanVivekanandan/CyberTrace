#!/usr/bin/env bash
# Runs every database test on a clean PostgreSQL 16 server.
# Usage: tests/run_all.sh <socket_dir> [port]    (server must be fresh; needs superuser "postgres")
# Prints one PASS/FAIL line per check and a summary. Exit 0 only if everything passed.
set -u
S=$1; PORT=${2:-5499}; HERE=$(cd "$(dirname "$0")" && pwd); DB=$(dirname "$HERE")
P="psql -h $S -p $PORT -U postgres -X"
OUT=$(mktemp -d); total=0; failed=0
step(){ local name=$1; shift; "$@" > "$OUT/$name.log" 2>&1; local rc=$?
  local p=$(grep -c 'PASS |' "$OUT/$name.log"); local f=$(grep -c 'FAIL |' "$OUT/$name.log")
  total=$((total+p+f)); failed=$((failed+f)); [ $rc -ne 0 ] && [ $f -eq 0 ] && failed=$((failed+1))
  printf '%-22s exit=%d pass=%d fail=%d\n' "$name" $rc $p $f
  grep -hE 'FAIL \||ERROR' "$OUT/$name.log" | sed 's/^psql:[^ ]* //' ; }

$P -q -c "SELECT version()" -At
$P -q <<'SQL'
DO $$ DECLARE r text[]; BEGIN
FOREACH r SLICE 1 IN ARRAY ARRAY[['t_capture','ct_capture'],['t_seal','ct_seal'],['t_dl','ct_evidence_download'],['t_relay','ct_relay'],
  ['t_api','ct_api'],['t_cap','ct_capture_lookup'],['t_worker','ct_worker'],['t_disp','ct_dispatcher']] LOOP
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r[2]) THEN EXECUTE format('CREATE ROLE %I NOLOGIN', r[2]); END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r[1]) THEN EXECUTE format('CREATE ROLE %I LOGIN IN ROLE %I', r[1], r[2]); END IF;
END LOOP; END $$;
SQL
$P -q -c "CREATE DATABASE evidence_test" -c "CREATE DATABASE case_test"

step apply_evidence  $P -d evidence_test -v ON_ERROR_STOP=1 -q -f "$DB/001_evidence_db.sql"
step apply_case      $P -d case_test     -v ON_ERROR_STOP=1 -q -f "$DB/002_case_db.sql"
$P -d evidence_test -q -f "$HERE/testkit.sql" >/dev/null; $P -d case_test -q -f "$HERE/testkit.sql" >/dev/null
step evidence        $P -d evidence_test -v ON_ERROR_STOP=1 -f "$HERE/evidence.sql"
step case_authz      $P -d case_test     -v ON_ERROR_STOP=1 -f "$HERE/case_authz.sql"
step case_flow       $P -d case_test     -v ON_ERROR_STOP=1 -f "$HERE/case_flow.sql"
step unicode_trgm    python3 -I "$HERE/unicode_trgm.py" $P -d case_test

# real login connections (not SET SESSION AUTHORIZATION)
login_checks(){
  r=$(psql -h $S -p $PORT -U t_cap -d case_test -X -At -c "SELECT case_id FROM control.resolve_route('c0000000-0000-0000-0000-000000000001','chat-1')")
  [ -z "$r" ] && echo "PASS | L01 t_cap login: revoked route no longer resolves" || echo "FAIL | L01 got $r"
  psql -h $S -p $PORT -U t_cap -d case_test -X -At -c "SELECT count(*) FROM control.thread_routes" 2>&1 | grep -q "permission denied" \
    && echo "PASS | L02 t_cap login: cannot read routes" || echo "FAIL | L02"
  psql -h $S -p $PORT -U t_api -d case_test -X -At -c "SELECT password_hash FROM control.users" 2>&1 | grep -q "permission denied" \
    && echo "PASS | L03 t_api login: password_hash not readable" || echo "FAIL | L03"
  r=$(psql -h $S -p $PORT -U t_worker -d case_test -X -At -c "SELECT count(*) FROM work.jobs")
  [ "$r" = "0" ] && echo "PASS | L04 t_worker login: no rows without case context" || echo "FAIL | L04 got $r"
  psql -h $S -p $PORT -U t_dl -d evidence_test -X -At -c "SELECT count(*) FROM capture.receipts" 2>&1 | grep -q "permission denied" \
    && echo "PASS | L05 t_dl login: no direct receipt access" || echo "FAIL | L05"
  r=$($P -d case_test -At -c "SELECT count(*) FROM pg_roles WHERE rolcanlogin AND (rolbypassrls OR rolsuper) AND rolname LIKE 't\_%'")
  [ "$r" = "0" ] && echo "PASS | L06 no runtime login role is superuser or BYPASSRLS" || echo "FAIL | L06"
}
step login_checks login_checks

# restart and dump/restore; checkpoint kept OUTSIDE the database (a file)
restore_checks(){
  $P -d evidence_test -At -c "SELECT entry_seq || ' ' || encode(entry_hash,'hex') FROM capture.manifest ORDER BY entry_seq DESC LIMIT 1" > "$OUT/checkpoint.txt"
  read SEQ HASH < "$OUT/checkpoint.txt"
  local before_e=$($P -d evidence_test -At -c "SELECT (SELECT count(*) FROM capture.receipts)||'/'||(SELECT count(*) FROM capture.events)||'/'||(SELECT count(*) FROM capture.manifest)")
  local before_c=$($P -d case_test -At -c "SELECT (SELECT count(*) FROM chat.dispatches)||'/'||(SELECT count(*) FROM intel.observations)||'/'||(SELECT count(*) FROM audit.journal)")
  if [ -n "${PGRESTART_CMD:-}" ]; then eval "$PGRESTART_CMD" && echo "PASS | R01 server restarted" || echo "FAIL | R01 restart"; fi
  r=$($P -d evidence_test -At -c "SELECT count(*) FROM capture.verify_manifest($SEQ, decode('$HASH','hex'))")
  [ "$r" = "0" ] && echo "PASS | R02 after restart: manifest verifies against the external checkpoint" || echo "FAIL | R02 problems=$r"
  pg_dump -h $S -p $PORT -U postgres -Fc evidence_test -f "$OUT/e.dump" && pg_dump -h $S -p $PORT -U postgres -Fc case_test -f "$OUT/c.dump"
  $P -q -c "CREATE DATABASE evidence_restored" -c "CREATE DATABASE case_restored"
  pg_restore -h $S -p $PORT -U postgres -d evidence_restored --exit-on-error "$OUT/e.dump" && pg_restore -h $S -p $PORT -U postgres -d case_restored --exit-on-error "$OUT/c.dump" \
    && echo "PASS | R03 pg_dump/pg_restore of both databases" || echo "FAIL | R03 restore"
  local after_e=$($P -d evidence_restored -At -c "SELECT (SELECT count(*) FROM capture.receipts)||'/'||(SELECT count(*) FROM capture.events)||'/'||(SELECT count(*) FROM capture.manifest)")
  local after_c=$($P -d case_restored -At -c "SELECT (SELECT count(*) FROM chat.dispatches)||'/'||(SELECT count(*) FROM intel.observations)||'/'||(SELECT count(*) FROM audit.journal)")
  [ "$before_e" = "$after_e" ] && [ "$before_c" = "$after_c" ] && echo "PASS | R04 row counts identical after restore ($after_e ; $after_c)" || echo "FAIL | R04 $before_e/$after_e $before_c/$after_c"
  r=$($P -d evidence_restored -At -c "SELECT count(*) FROM capture.verify_manifest($SEQ, decode('$HASH','hex'))")
  [ "$r" = "0" ] && echo "PASS | R05 restored evidence verifies against the external checkpoint" || echo "FAIL | R05 problems=$r"
  r=$($P -d case_restored -At -c "SELECT proowner::regrole FROM pg_proc WHERE proname = 'claim_job'")
  [ "$r" = "ct_definer" ] && echo "PASS | R06 definer ownership survives restore" || echo "FAIL | R06 owner=$r"
  cnt(){ printf "BEGIN;\nSELECT testkit.ctx('%s','d0000000-0000-0000-0000-000000000001');\nSELECT count(*) FROM chat.dispatches;\nCOMMIT;\n" "$1" \
         | psql -h $S -p $PORT -U t_api -d case_restored -X -At -q | grep -E '^[0-9]+$' | tail -1; }
  r=$(cnt a0000000-0000-0000-0000-000000000004); r2=$(cnt a0000000-0000-0000-0000-000000000001)
  [ "$r" = "0" ] && [ "$r2" -gt 0 ] && echo "PASS | R07 RLS intact after restore (non-member 0 rows, lead $r2 rows)" || echo "FAIL | R07 nonmember=$r lead=$r2"
}
step restart_restore restore_checks

echo "TOTAL checks=$total failed=$failed"
[ $failed -eq 0 ]
