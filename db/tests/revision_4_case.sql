-- case_db revision 4 tests. Runs after the baseline tests, with testkit and the t_* logins.
-- Own tenant 19, users a9, cases d9, so nothing depends on what the baseline tests left behind.
\set ON_ERROR_STOP 1
\set QUIET 1
\set lead '\'a9000000-0000-0000-0000-000000000001\''
\set member '\'a9000000-0000-0000-0000-000000000002\''
\set viewer '\'a9000000-0000-0000-0000-000000000003\''
\set outsider '\'a9000000-0000-0000-0000-000000000004\''
\set case1 '\'d9000000-0000-0000-0000-000000000001\''
\set case2 '\'d9000000-0000-0000-0000-000000000002\''

INSERT INTO control.tenants (tenant_id, name) VALUES ('19000000-0000-0000-0000-000000000001', 'Revision 4 tests');
INSERT INTO control.users (user_id, tenant_id, email, display_name, password_hash, role)
  SELECT ('a9000000-0000-0000-0000-00000000000' || n)::uuid, '19000000-0000-0000-0000-000000000001',
         'r4-' || n || '@t9', 'User ' || n, 'fake', 'investigator' FROM generate_series(1, 4) n;

SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx(:lead, NULL);
SELECT control.create_case(:case1, 'R4-1', 'Revision 4', NULL, 'live', NULL);
SELECT control.create_case(:case2, 'R4-2', 'Revision 4 second', NULL, 'live', NULL);
SELECT control.grant_membership(:case1, :member, 'member');
SELECT control.grant_membership(:case1, :viewer, 'viewer');
COMMIT;

\echo '--- S: approved sources'
CREATE FUNCTION pg_temp.request(id text, who uuid, u text, r text DEFAULT NULL) RETURNS void LANGUAGE sql AS $$
  INSERT INTO control.approved_sources (source_id, case_id, url, source_ref, scope, requested_by)
  VALUES (('59000000-0000-0000-0000-00000000000' || id)::uuid, 'd9000000-0000-0000-0000-000000000001', u, r, 'page', who);
$$;
BEGIN; SELECT testkit.ctx(:member, :case1);
SELECT pg_temp.request('1', :member, 'https://shop.example/scam');
SELECT pg_temp.request('2', :member, NULL, 'Sample source sheet, row 4');
SELECT testkit.ok('S01 a member requests a URL and a reference; neither is approved',
  (SELECT count(*) FROM control.approved_sources WHERE approved_at IS NULL) = 2);
SELECT testkit.expect_error($q$SELECT pg_temp.request('3', 'a9000000-0000-0000-0000-000000000001', 'https://x.example')$q$,
  'S02 a request cannot be made in another name', '42501', 'row-level security');
SELECT testkit.expect_error($q$INSERT INTO control.approved_sources (source_id, case_id, url, scope, requested_by, approved_by, approved_at)
  VALUES (gen_random_uuid(), 'd9000000-0000-0000-0000-000000000001', 'https://x.example', 'page',
  'a9000000-0000-0000-0000-000000000002', 'a9000000-0000-0000-0000-000000000002', now())$q$,
  'S03 a request cannot approve itself', '42501', 'permission denied');
SELECT testkit.expect_error($q$UPDATE control.approved_sources SET approved_at = now()$q$, 'S04 no direct update', '42501', 'permission denied');
SELECT testkit.expect_error($q$SELECT control.approve_source('59000000-0000-0000-0000-000000000001')$q$, 'S05 a member cannot approve', 'CT403', 'lead');
SELECT testkit.expect_error($q$SELECT pg_temp.request('3', 'a9000000-0000-0000-0000-000000000002', 'ftp://x.example')$q$,
  'S06 only web addresses', '23514', 'approved_sources_url_check');
SELECT testkit.expect_error($q$SELECT pg_temp.request('3', 'a9000000-0000-0000-0000-000000000002', 'https://x.example', 'both')$q$,
  'S07 exactly one target', '23514', 'approved_sources_one_target_ck');
COMMIT;
BEGIN; SELECT testkit.ctx(:viewer, :case1);
SELECT testkit.expect_error($q$SELECT pg_temp.request('3', 'a9000000-0000-0000-0000-000000000003', 'https://x.example')$q$,
  'S08 a viewer cannot request', '42501', 'row-level security');
SELECT testkit.expect_error($q$SELECT control.revoke_source('59000000-0000-0000-0000-000000000001')$q$, 'S09 a viewer cannot revoke', 'CT403', 'member');
COMMIT;
BEGIN; SELECT testkit.ctx(:outsider, :case1);
SELECT testkit.ok('S10 a non-member sees no source', (SELECT count(*) FROM control.approved_sources) = 0);
SELECT testkit.expect_error($q$SELECT control.approve_source('59000000-0000-0000-0000-000000000001')$q$, 'S11 a non-member cannot approve', 'CT403', 'lead');
SELECT testkit.expect_error($q$SELECT control.approve_source(gen_random_uuid())$q$, 'S12 an unknown source looks the same as a forbidden one', 'CT403', 'lead');
COMMIT;
BEGIN; SELECT testkit.ctx(:lead, :case1);
SELECT control.approve_source('59000000-0000-0000-0000-000000000001');
SELECT testkit.ok('S13 the lead approves, by name, and it is audited', EXISTS (SELECT 1 FROM control.approved_sources
  WHERE source_id = '59000000-0000-0000-0000-000000000001' AND approved_by = :lead AND approved_at IS NOT NULL)
  AND EXISTS (SELECT 1 FROM audit.journal WHERE action = 'source.approve' AND actor_id = :lead));
SELECT testkit.expect_error($q$SELECT control.approve_source('59000000-0000-0000-0000-000000000001')$q$, 'S14 not approved twice', 'CT422', 'already');
COMMIT;
BEGIN; SELECT testkit.ctx(:member, :case1);
SELECT control.revoke_source('59000000-0000-0000-0000-000000000001');
SELECT control.revoke_source('59000000-0000-0000-0000-000000000002');
SELECT testkit.ok('S15 a member revokes and it is audited', (SELECT count(*) FROM audit.journal WHERE action = 'source.revoke') = 2);
SELECT testkit.expect_error($q$SELECT control.revoke_source('59000000-0000-0000-0000-000000000001')$q$, 'S16 not revoked twice', 'CT422', 'already');
COMMIT;
BEGIN; SELECT testkit.ctx(:lead, :case1);
SELECT testkit.expect_error($q$SELECT control.approve_source('59000000-0000-0000-0000-000000000002')$q$, 'S17 a revoked request cannot be approved', 'CT422', 'revoked');
COMMIT;

\echo '--- N: sessions'
BEGIN; SELECT testkit.ctx(NULL, NULL);
SELECT control.create_session(sha256('live'), :lead, '30 minutes', '8 hours');
SELECT control.create_session(sha256('idle'), :member, '30 minutes', '8 hours');
SELECT control.create_session(sha256('expired'), :viewer, '30 minutes', '8 hours');
SELECT control.create_session(sha256('disabled'), :outsider, '30 minutes', '8 hours');
SELECT testkit.ok('N01 a live session returns its user before any context is set',
  (SELECT user_id FROM control.resolve_session(sha256('live'))) = :lead);
SELECT testkit.ok('N02 an unknown token returns nothing', NOT EXISTS (SELECT 1 FROM control.resolve_session(sha256('forged'))));
SELECT testkit.expect_error('SELECT * FROM control.sessions', 'N03 the API cannot read the table', '42501', 'permission denied');
SELECT testkit.expect_error($q$SELECT control.create_session('short', 'a9000000-0000-0000-0000-000000000001', '1 minute', '1 hour')$q$,
  'N04 only a SHA-256 is stored', '23514', 'sessions_token_sha256_check');
SELECT testkit.expect_error($q$SELECT control.create_session(sha256('x'), gen_random_uuid(), '1 minute', '1 hour')$q$, 'N05 unknown user', 'CT403', 'unknown');
COMMIT;
RESET SESSION AUTHORIZATION;
UPDATE control.sessions SET last_seen_at = now() - interval '31 minutes' WHERE token_sha256 = sha256('idle');
UPDATE control.sessions SET created_at = now() - interval '9 hours', expires_at = now() - interval '1 second' WHERE token_sha256 = sha256('expired');
UPDATE control.sessions SET last_seen_at = now() - interval '10 minutes' WHERE token_sha256 = sha256('live');
UPDATE control.users SET disabled_at = now() WHERE user_id = :outsider;
SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx(NULL, NULL);
SELECT testkit.ok('N06 idle, expired and disabled sessions return nothing', NOT EXISTS (
  SELECT 1 FROM unnest(ARRAY['idle','expired','disabled']) t, control.resolve_session(sha256(t::bytea))));
SELECT testkit.ok('N07 a used session returns its user', EXISTS (SELECT 1 FROM control.resolve_session(sha256('live'))));
SELECT testkit.expect_error($q$SELECT control.create_session(sha256('x'), 'a9000000-0000-0000-0000-000000000004', '1 minute', '1 hour')$q$,
  'N08 a disabled user gets no session', 'CT403', 'disabled');
SELECT control.create_session(sha256('idle2'), :member, '30 minutes', '8 hours');
COMMIT;
RESET SESSION AUTHORIZATION;
SELECT testkit.ok('N09 use extends the idle time', (SELECT last_seen_at > now() - interval '1 minute' FROM control.sessions WHERE token_sha256 = sha256('live')));
SELECT testkit.ok('N10 a new login removes the user''s dead sessions only', (SELECT array_agg(token_sha256) FROM control.sessions WHERE user_id = :member) = ARRAY[sha256('idle2')]);
SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx(NULL, NULL);
SELECT control.revoke_session(sha256('live'));
SELECT testkit.ok('N11 a revoked session returns nothing', NOT EXISTS (SELECT 1 FROM control.resolve_session(sha256('live'))));
COMMIT;
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_worker;
SELECT testkit.expect_error($q$SELECT * FROM control.resolve_session(sha256('live'))$q$, 'N12 services cannot use sessions', '42501', 'permission denied');
RESET SESSION AUTHORIZATION;

\echo '--- K: idempotency keys'
SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx(:lead, NULL);
INSERT INTO control.idempotency_keys (user_id, command, key, request_sha256) VALUES (:lead, 'case.create', 'k1', sha256('body'));
UPDATE control.idempotency_keys SET response_status = 201, response_body = '{"id": 1}' WHERE command = 'case.create' AND key = 'k1';
SELECT testkit.ok('K01 the owner stores and reads a response', (SELECT response_body FROM control.idempotency_keys WHERE key = 'k1') = '{"id": 1}');
SELECT testkit.expect_error($q$INSERT INTO control.idempotency_keys (user_id, command, key, request_sha256)
  VALUES ('a9000000-0000-0000-0000-000000000001', 'case.create', 'k1', sha256('body'))$q$, 'K02 one row per user, command and key', '23505', 'idempotency_keys_pkey');
INSERT INTO control.idempotency_keys (user_id, command, key, request_sha256) VALUES (:lead, 'other.command', 'k1', sha256('body'));
SELECT testkit.ok('K03 the same key is free for another command', true);
WITH changed AS (UPDATE control.idempotency_keys SET response_body = '{}' WHERE command = 'case.create' RETURNING 1)
  SELECT count(*) AS changed FROM changed \gset
SELECT testkit.ok('K04 a stored response cannot be replaced', :changed = 0);
SELECT testkit.expect_error($q$UPDATE control.idempotency_keys SET request_sha256 = sha256('other')$q$, 'K05 the request digest is fixed', '42501', 'permission denied');
COMMIT;
BEGIN; SELECT testkit.ctx(:member, NULL);
SELECT testkit.ok('K06 another user sees nothing', (SELECT count(*) FROM control.idempotency_keys) = 0);
INSERT INTO control.idempotency_keys (user_id, command, key, request_sha256) VALUES (:member, 'case.create', 'k1', sha256('body'));
SELECT testkit.ok('K07 another user can use the same key', true);
SELECT testkit.expect_error($q$INSERT INTO control.idempotency_keys (user_id, command, key, request_sha256)
  VALUES ('a9000000-0000-0000-0000-000000000001', 'x', 'k2', sha256('body'))$q$, 'K08 no key in another name', '42501', 'row-level security');
COMMIT;
RESET SESSION AUTHORIZATION;

\echo '--- P: uploads, job types, agents, pages'
INSERT INTO channel.connections (connection_id, tenant_id, provider, label, account_ref, environment, receive_mode) VALUES
  ('c9000000-0000-0000-0000-000000000001', '19000000-0000-0000-0000-000000000001', 'upload', 'Uploads', 'uploads-r4', 'authorized_test', 'upload');
SELECT testkit.ok('P01 an upload connection is accepted', true);
SELECT testkit.expect_error($q$INSERT INTO channel.connections (connection_id, tenant_id, provider, label, account_ref, environment, receive_mode) VALUES
  (gen_random_uuid(), '19000000-0000-0000-0000-000000000001', 'telegram', 'x', 'x-r4', 'authorized_test', 'upload')$q$,
  'P02 only the upload provider receives uploads', '23514', 'connections_upload_mode_ck');
SET SESSION AUTHORIZATION t_worker;
BEGIN; SELECT testkit.ctx(NULL, :case1);
INSERT INTO work.jobs (job_id, case_id, work_key, job_type, payload, next_run_at)
  SELECT gen_random_uuid(), :case1, 'r4-' || t, t, '{}', now() + interval '1 day' FROM unnest(ARRAY['document_extraction','source_fetch','browser_session']) t;
SELECT testkit.ok('P03 the three new job types are accepted', true);
SELECT testkit.expect_error($q$INSERT INTO work.jobs (job_id, case_id, work_key, job_type, payload)
  VALUES (gen_random_uuid(), 'd9000000-0000-0000-0000-000000000001', 'r4-x', 'mining', '{}')$q$, 'P04 an unknown job type is refused', '23514', 'jobs_job_type_check');
CREATE FUNCTION pg_temp.run(a text, n int, location text) RETURNS void LANGUAGE sql AS $$
  INSERT INTO work.agent_runs (run_id, case_id, job_id, attempt, invocation_no, agent, model_name, model_location, prompt_version, schema_version)
  SELECT gen_random_uuid(), case_id, job_id, 1, n, a, 'm', location, 'p1', '1' FROM work.jobs WHERE work_key = 'r4-source_fetch';
$$;
SELECT pg_temp.run(a, n::int, 'local') FROM unnest(ARRAY['document_analysis','collection','communication_analysis','browser_navigator']) WITH ORDINALITY x(a, n);
SELECT testkit.ok('P05 the four new agents are accepted with a local model', (SELECT count(*) FROM work.agent_runs) = 4);
SELECT testkit.expect_error(format('SELECT pg_temp.run(%L, 9, ''external_approved'')', a), 'P06 no external model on a live case: ' || a, 'CT403', 'external')
  FROM unnest(ARRAY['document_analysis','collection','communication_analysis','browser_navigator']) a;
SELECT testkit.expect_error($q$UPDATE work.agent_runs SET model_location = 'external_approved'$q$, 'P07 nor by changing a run later', 'CT403', 'external');
SELECT testkit.expect_error($q$SELECT pg_temp.run('oracle', 9, 'local')$q$, 'P08 an unknown agent is refused', '23514', 'agent_runs_agent_check');

INSERT INTO work.inbox (tenant_id, event_id, case_id, kind, origin, capture_seq, text_sha256) VALUES
  ('19000000-0000-0000-0000-000000000001', 'e9000000-0000-0000-0000-000000000002', :case1, 'document_uploaded', 'system', 1, sha256('t'));
INSERT INTO intel.extractions (extraction_id, case_id, event_id, event_revision, text_sha256, processor_version, state) VALUES
  ('e9100000-0000-0000-0000-000000000001', :case1, 'e9000000-0000-0000-0000-000000000002', 2, sha256('t'), 'doc-1', 'COMPLETE');
INSERT INTO intel.observations (observation_id, case_id, extraction_id, origin, obs_type, raw_value, claim_type, polarity, speaker_role) VALUES
  ('e9200000-0000-0000-0000-000000000001', :case1, 'e9100000-0000-0000-0000-000000000001', 'extracted', 'phone', '98', 'observed', 'affirmed', 'unknown');
CREATE FUNCTION pg_temp.source(kind text, page int, start int) RETURNS void LANGUAGE sql AS $$
  INSERT INTO intel.observation_sources (case_id, observation_id, event_id, text_sha256, start_cp, end_cp, excerpt, source_kind, page)
  VALUES ('d9000000-0000-0000-0000-000000000001', 'e9200000-0000-0000-0000-000000000001', 'e9000000-0000-0000-0000-000000000002',
          sha256('t'), start, start + 2, '98', kind, page);
$$;
SELECT pg_temp.source('document', 3, 0);
SELECT testkit.ok('P09 a document finding is an observation with a page', (SELECT page FROM intel.observation_sources) = 3);
SELECT testkit.expect_error('SELECT pg_temp.source(''document'', NULL, 5)', 'P10 a document source needs a page', '23514', 'observation_sources_page_ck');
SELECT testkit.expect_error('SELECT pg_temp.source(''document'', 0, 5)', 'P11 pages start at 1', '23514', 'observation_sources_page_ck');
SELECT testkit.expect_error('SELECT pg_temp.source(''message'', 1, 5)', 'P12 a message has no page', '23514', 'observation_sources_page_ck');
SELECT testkit.ok('P13 older code that names no source kind still means a message', (SELECT column_default FROM information_schema.columns
  WHERE table_schema = 'intel' AND table_name = 'observation_sources' AND column_name = 'source_kind') = '''message''::text');
COMMIT;

\echo '--- Q: one correlation run per case'
RESET SESSION AUTHORIZATION;
UPDATE work.jobs SET status = 'COMPLETE', lease_token = NULL, lease_until = NULL WHERE job_type = 'correlation';
INSERT INTO work.jobs (job_id, case_id, work_key, job_type, payload, next_run_at) VALUES
  ('79000000-0000-0000-0000-000000000001', :case1, 'q1', 'correlation', '{}', now() - interval '4 minutes'),
  ('79000000-0000-0000-0000-000000000002', :case1, 'q2', 'correlation', '{}', now() - interval '3 minutes'),
  ('79000000-0000-0000-0000-000000000003', :case2, 'q3', 'correlation', '{}', now() - interval '2 minutes'),
  ('79000000-0000-0000-0000-000000000004', :case1, 'q4', 'source_fetch', '{}', now() - interval '1 minute');
SET SESSION AUTHORIZATION t_worker;
CREATE TEMP TABLE claims (n serial, job_id uuid, token uuid);
INSERT INTO claims (job_id, token) SELECT job_id, lease_token FROM work.claim_job(ARRAY['correlation']);
INSERT INTO claims (job_id, token) SELECT job_id, lease_token FROM work.claim_job(ARRAY['correlation','source_fetch']);
INSERT INTO claims (job_id, token) SELECT job_id, lease_token FROM work.claim_job(ARRAY['correlation','source_fetch']);
SELECT testkit.ok('Q01 a busy case is skipped; another case and another job type are not', (SELECT array_agg(right(job_id::text, 1) ORDER BY n) FROM claims) = ARRAY['1','3','4']);
SELECT testkit.ok('Q02 the second job waits while the first is leased', NOT EXISTS (SELECT 1 FROM work.claim_job(ARRAY['correlation'])));
SELECT work.heartbeat(job_id, token) FROM claims WHERE n = 1;
SELECT testkit.ok('Q03 and while it is running', NOT EXISTS (SELECT 1 FROM work.claim_job(ARRAY['correlation'])));
SELECT work.complete_job(job_id, token, 'COMPLETE') FROM claims WHERE n = 1;
SELECT testkit.ok('Q04 it is claimed once the first is complete',
  (SELECT job_id FROM work.claim_job(ARRAY['correlation'], '0 seconds')) = '79000000-0000-0000-0000-000000000002');
SELECT testkit.ok('Q05 an expired correlation lease is reclaimed with the next attempt', (SELECT attempts FROM work.claim_job(ARRAY['correlation'])) = 2);
RESET SESSION AUTHORIZATION;
UPDATE work.jobs SET status = 'QUEUED', lease_token = NULL, lease_until = NULL, attempts = max_attempts WHERE work_key = 'q2';
SET SESSION AUTHORIZATION t_worker;
SELECT testkit.ok('Q06 too many attempts returns nothing', NOT EXISTS (SELECT 1 FROM work.claim_job(ARRAY['correlation'])));
RESET SESSION AUTHORIZATION;
SELECT testkit.ok('Q07 and moves the job to dead letter', (SELECT status FROM work.jobs WHERE work_key = 'q2') = 'DEAD_LETTER');
