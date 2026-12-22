# CyberTrace database schemas (revision 3, 2026-12-21)

| File | Database | What it creates |
| --- | --- | --- |
| 001_evidence_db.sql | evidence_db (A) | capture.* append-only originals, connected hash-chained manifest with verifier, case-checked download functions, transport.outbox; roles ct_capture, ct_relay, ct_seal, ct_evidence_reader, ct_evidence_download, ct_evidence_owner (no login) |
| 002_case_db.sql | case_db (B) | control, channel, work, chat, intel, reports, audit, workflow schemas; RLS on every case table; narrow definer functions owned by ct_definer (no login, BYPASSRLS); roles ct_api, ct_relay, ct_worker, ct_dispatcher, ct_capture_lookup |
| tests/testkit.sql | both | `expect_error(sql, label, sqlstate, constraint-or-message)` and `ok(label, condition)` |
| tests/evidence.sql | A | 34 checks: digests, tenant/connection agreement, duplicates vs conflicts, append-only, manifest link/payload/tamper detection, external checkpoint, case-scoped downloads |
| tests/case_authz.sql | B | 54 checks: case creation, membership, disabled/revoked/cross-tenant users, password hash, capture route lookup, job claim and fencing, agent runs, same-case FKs |
| tests/case_flow.sql | B | 54 checks: staleness gate, dispatch state machine, pause barrier, takeover, expired lease, UNKNOWN reconciliation, consent revocation, intelligence attribution rules, snapshots and reports, cross-case matches |
| tests/unicode_trgm.py | B | 7 checks: Tamil/mixed/emoji offsets and digests Python vs PostgreSQL, NFC; trigram threshold table |
| tests/run_all.sh | both | runs everything plus real-login checks (6) and restart + pg_dump/pg_restore checks (7) |
| tests/last_run.txt | | output of the last full run |
| archive/rev2/ | | previous revision and its tests, unchanged |

Run (fresh PostgreSQL 16, superuser `postgres`, needed once because the migration creates a BYPASSRLS role):

```bash
PGRESTART_CMD='pg_ctl -D <datadir> -w restart -m fast' bash tests/run_all.sh <socket_dir_or_host> 5432
```

Last result: 162 checks, 0 failed, PostgreSQL 16.15, 2026-12-21 (see tests/last_run.txt). These are schema-level results; app-level integration tests are listed in the validation report.

Rules the app must follow (the database cannot enforce these alone):
- Every API transaction starts with `SELECT set_config('app.user_id', $1, true), set_config('app.case_id', $2, true)` after authenticating the session. The database trusts the API for identity.
- Login users get exactly one ct_* group role. Never connect the app as an owner, ct_definer or a superuser.
- Login: `control.auth_lookup(email)`; never select `password_hash`.
- Capture: `control.resolve_route(connection_id, thread_ref)` and `control.resolve_connection(connection_id)` only.
- Workers: `work.claim_job()`, then do the work in one transaction whose LAST statement is `work.complete_job(job, token, outcome)`. If the lease was lost it raises and every business write in that transaction rolls back. Long jobs call `work.heartbeat()`.
- Dispatcher: start the HTTP call only if `lease_until > now() + http_timeout`; every finishing UPDATE includes `AND lease_token = :mine` and treats 0 rows as lost. The reconciler calls `chat.reap_abandoned_dispatches()` and `control.expire_engagements()` every 15 s.
- Staleness gate: read all inbound message event IDs for the thread from evidence_db while holding the engagement lock, then call `chat.proposal_gate(proposal_id, ids)`. Proposals store `context_event_ids` and `summary_id`.
- Engagement changes go through `control.engagement_command()` and `control.revoke_consent()` only.
- Snapshots: write inputs and items while BUILDING; the database computes coverage on READY. A final report needs complete coverage.
- Provider webhooks are deduplicated by provider event keys (`events_key_uq`), never by the investigator `Idempotency-Key` header.
- Offsets in observation_sources are Unicode code points (Python `str` indices). JavaScript uses UTF-16 units and must convert.
- Checkpoint: after each seal batch, export `(entry_seq, entry_hash)` of the head to a file outside the database host; verify with `capture.verify_manifest(seq, hash)`.
