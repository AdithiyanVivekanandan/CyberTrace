-- case_db rev 3 tests, part 1: runtime roles, RLS, membership, same-case integrity, engagement control.
-- Run as superuser on a fresh database after 002 + testkit.sql. Runtime steps use SET SESSION AUTHORIZATION <login role>.
-- IDs: tenants 1x, users a/b, connections c, cases d, participants e, engagements f, routes 9, threads 91, events ee.
\set ON_ERROR_STOP 1
\set QUIET 1

-- ---------- seed (superuser = migration/admin tooling) ----------
INSERT INTO control.tenants (tenant_id, name) VALUES
 ('10000000-0000-0000-0000-000000000001','TN Cyber Crime Wing (test)'), ('10000000-0000-0000-0000-000000000002','Other tenant');
INSERT INTO control.users (user_id, tenant_id, email, display_name, password_hash, role) VALUES
 ('a0000000-0000-0000-0000-000000000001','10000000-0000-0000-0000-000000000001','lead@t1','Lead','argon2$x','investigator'),
 ('a0000000-0000-0000-0000-000000000002','10000000-0000-0000-0000-000000000001','member@t1','Member','argon2$x','investigator'),
 ('a0000000-0000-0000-0000-000000000003','10000000-0000-0000-0000-000000000001','viewer@t1','Viewer','argon2$x','investigator'),
 ('a0000000-0000-0000-0000-000000000004','10000000-0000-0000-0000-000000000001','other@t1','Other','argon2$x','investigator'),
 ('a0000000-0000-0000-0000-000000000005','10000000-0000-0000-0000-000000000001','disabled@t1','Disabled','argon2$x','investigator'),
 ('a0000000-0000-0000-0000-000000000006','10000000-0000-0000-0000-000000000001','super@t1','Supervisor','argon2$x','supervisor'),
 ('a0000000-0000-0000-0000-000000000007','10000000-0000-0000-0000-000000000001','admin@t1','Admin','argon2$x','admin'),
 ('b0000000-0000-0000-0000-000000000001','10000000-0000-0000-0000-000000000002','x@t2','X','argon2$x','investigator');
INSERT INTO channel.connections (connection_id, tenant_id, provider, label, account_ref, environment, receive_mode, auth_state) VALUES
 ('c0000000-0000-0000-0000-000000000001','10000000-0000-0000-0000-000000000001','telegram','TG test bot','@ct_test_bot','authorized_test','webhook','CONNECTED'),
 ('c0000000-0000-0000-0000-000000000002','10000000-0000-0000-0000-000000000002','telegram','T2 bot','@t2_bot','authorized_test','webhook','CONNECTED'),
 ('c0000000-0000-0000-0000-000000000003','10000000-0000-0000-0000-000000000001','simulated','Sim','sim-1','simulated','fixture','SIMULATED');

\echo '--- C: case creation and membership (as t_api)'
SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000001', NULL);
SELECT testkit.ok('C01 investigator creates a case and becomes its lead',
  control.create_case('d0000000-0000-0000-0000-000000000001','CT-2026-001','Task scam','task_based','live',NULL) IS NOT NULL);
SELECT testkit.ok('C01b lead membership row created', control.member_role('d0000000-0000-0000-0000-000000000001') = 'lead');
SELECT control.grant_membership('d0000000-0000-0000-0000-000000000001','a0000000-0000-0000-0000-000000000002','member');
SELECT control.grant_membership('d0000000-0000-0000-0000-000000000001','a0000000-0000-0000-0000-000000000003','viewer');
SELECT control.grant_membership('d0000000-0000-0000-0000-000000000001','a0000000-0000-0000-0000-000000000005','member');
SELECT control.grant_membership('d0000000-0000-0000-0000-000000000001','a0000000-0000-0000-0000-000000000006','viewer');
SELECT testkit.ok('C02 grants succeed; memberships are not listable without a case context', (SELECT count(*) FROM control.case_members WHERE case_id = 'd0000000-0000-0000-0000-000000000001') = 0);
COMMIT;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('C03 with case context the lead sees 5 memberships', (SELECT count(*) FROM control.case_members) = 5);
SELECT testkit.expect_error($q$SELECT control.grant_membership('d0000000-0000-0000-0000-000000000001','b0000000-0000-0000-0000-000000000001','viewer')$q$,
  'C04 cannot grant a user from another tenant', 'CT403', 'tenant');
SELECT control.create_case('d0000000-0000-0000-0000-000000000004','CT-2026-004','Simulation case','ecommerce','simulation',NULL);
COMMIT;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000004', NULL);
SELECT control.create_case('d0000000-0000-0000-0000-000000000002','CT-2026-002','Other case','investment_trading','live',NULL);
COMMIT;
BEGIN; SELECT testkit.ctx('b0000000-0000-0000-0000-000000000001', NULL);
SELECT control.create_case('d0000000-0000-0000-0000-000000000003','T2-001','Tenant 2 case','other_financial','live',NULL);
COMMIT;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000007', NULL);
SELECT testkit.expect_error($q$SELECT control.create_case(gen_random_uuid(),'CT-X','x',NULL,NULL,NULL)$q$, 'C05 admin role cannot create cases', 'CT403', NULL);
COMMIT;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000003', 'd0000000-0000-0000-0000-000000000001');
SELECT testkit.expect_error($q$SELECT control.grant_membership('d0000000-0000-0000-0000-000000000001','a0000000-0000-0000-0000-000000000004','member')$q$,
  'C06 viewer cannot grant membership', 'CT403', 'lead');
COMMIT;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000002', 'd0000000-0000-0000-0000-000000000001');
SELECT testkit.expect_error($q$SELECT control.grant_membership('d0000000-0000-0000-0000-000000000001','a0000000-0000-0000-0000-000000000004','lead')$q$,
  'C07 member cannot grant membership', 'CT403', 'lead');
SELECT testkit.expect_error($q$INSERT INTO control.case_members (case_id, user_id, role, granted_by) VALUES
  ('d0000000-0000-0000-0000-000000000002','a0000000-0000-0000-0000-000000000002','lead','a0000000-0000-0000-0000-000000000002')$q$,
  'D01 API session cannot write case_members directly', '42501', 'permission denied');
SELECT testkit.expect_error($q$SELECT password_hash FROM control.users$q$, 'D02 API cannot select password_hash', '42501', 'permission denied');
SELECT testkit.ok('D02b auth_lookup returns the hash for login only', (SELECT count(*) FROM control.auth_lookup('member@t1')) = 1);
SELECT testkit.ok('D03 users visible only within own tenant', (SELECT count(*) FROM control.users) = 7);
SELECT testkit.ok('D04 connections visible only within own tenant', (SELECT count(*) FROM channel.connections) = 2);
COMMIT;
RESET SESSION AUTHORIZATION;
UPDATE control.users SET disabled_at = now() WHERE user_id = 'a0000000-0000-0000-0000-000000000005';
SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000005', NULL);
SELECT testkit.expect_error($q$SELECT control.create_case(gen_random_uuid(),'CT-D','x',NULL,NULL,NULL)$q$, 'C08 disabled user cannot create a case', 'CT403', NULL);
COMMIT;

\echo '--- engagement setup (as t_api, lead)'
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001');
INSERT INTO control.test_participants (participant_id, case_id, label, consent_ref, consent_at) VALUES
 ('e0000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001','Volunteer A','CONSENT-001',now());
SELECT testkit.expect_error($q$INSERT INTO control.engagements (engagement_id, tenant_id, case_id, participant_id, connection_id, objective, reply_allowed,
  allowed_actions, expires_at, created_by, mode, approved_by) VALUES (gen_random_uuid(),'10000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001',
  'e0000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001','x',true,'{auto_reply}',now()+interval '1 day',
  'a0000000-0000-0000-0000-000000000001','ACTIVE','a0000000-0000-0000-0000-000000000001')$q$,
  'C09 engagement cannot be inserted already ACTIVE', 'CT422', 'PENDING');
SELECT testkit.expect_error($q$INSERT INTO control.engagements (engagement_id, tenant_id, case_id, participant_id, connection_id, objective, expires_at, created_by)
  VALUES (gen_random_uuid(),'10000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001','e0000000-0000-0000-0000-000000000001',
  'c0000000-0000-0000-0000-000000000002','x',now()+interval '1 day','a0000000-0000-0000-0000-000000000001')$q$,
  'D05 engagement on another tenant''s connection', '23503', NULL);
INSERT INTO control.engagements (engagement_id, tenant_id, case_id, participant_id, connection_id, objective, reply_allowed, allowed_actions, expires_at, created_by)
VALUES ('f0000000-0000-0000-0000-000000000001','10000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001',
  'e0000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001','Identify payment handles',true,'{auto_reply,ask_questions}',
  now()+interval '1 day','a0000000-0000-0000-0000-000000000001');
INSERT INTO control.thread_routes (route_id, case_id, engagement_id, connection_id, provider_thread_ref, created_by) VALUES
 ('90000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001','f0000000-0000-0000-0000-000000000001',
  'c0000000-0000-0000-0000-000000000001','chat-1','a0000000-0000-0000-0000-000000000001'),
 ('90000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000001','f0000000-0000-0000-0000-000000000001',
  'c0000000-0000-0000-0000-000000000001','chat-2','a0000000-0000-0000-0000-000000000001');
COMMIT;

BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000003','d0000000-0000-0000-0000-000000000001');
SELECT testkit.expect_error($q$SELECT * FROM control.engagement_command('f0000000-0000-0000-0000-000000000001','approve',1,'k-v1',sha256('\x01'::bytea))$q$,
  'C10 viewer cannot approve', 'CT403', NULL);
SELECT testkit.expect_error($q$UPDATE control.engagements SET mode = 'ACTIVE'$q$, 'D06 no direct UPDATE of engagements (viewer)', '42501', 'permission denied');
SELECT testkit.expect_error($q$INSERT INTO intel.remarks (remark_id, case_id, target_kind, target_id, author_id, body) VALUES
  (gen_random_uuid(),'d0000000-0000-0000-0000-000000000001','case','d0000000-0000-0000-0000-000000000001','a0000000-0000-0000-0000-000000000003','hi')$q$,
  'D07 viewer cannot write case rows (RLS write policy)', '42501', 'row-level security');
SELECT testkit.ok('D07b viewer can read the case', (SELECT count(*) FROM control.engagements) = 1);
COMMIT;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000001');
SELECT testkit.expect_error($q$SELECT * FROM control.engagement_command('f0000000-0000-0000-0000-000000000001','approve',1,'k-m1',sha256('\x01'::bytea))$q$,
  'C11 member cannot approve (lead only)', 'CT403', 'lead');
SELECT testkit.expect_error($q$UPDATE control.engagements SET mode = 'ACTIVE'$q$, 'D08 no direct UPDATE of engagements (member)', '42501', 'permission denied');
COMMIT;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001');
SELECT testkit.expect_error($q$SELECT * FROM control.engagement_command('f0000000-0000-0000-0000-000000000001','approve',7,'k-l0',sha256('\x01'::bytea))$q$,
  'C12 stale expected epoch rejected', 'CT409', 'epoch');
SELECT testkit.ok('C13 lead approves: ACTIVE epoch 2',
  (SELECT (mode, epoch) = ('ACTIVE', 2) FROM control.engagement_command('f0000000-0000-0000-0000-000000000001','approve',1,'k-l1',sha256('\x01'::bytea))));
SELECT testkit.ok('C14 same idempotency key + same request = same result, no new epoch',
  (SELECT epoch = 2 FROM control.engagement_command('f0000000-0000-0000-0000-000000000001','approve',1,'k-l1',sha256('\x01'::bytea))));
SELECT testkit.expect_error($q$SELECT * FROM control.engagement_command('f0000000-0000-0000-0000-000000000001','pause',2,'k-l1',sha256('\x02'::bytea))$q$,
  'C15 same idempotency key, different request', 'CT410', NULL);
COMMIT;
RESET SESSION AUTHORIZATION;

\echo '--- C: capture route resolution (as t_cap)'
SET SESSION AUTHORIZATION t_cap;
SELECT testkit.ok('C16 capture resolves the routed thread to its case without any case context',
  (SELECT case_id FROM control.resolve_route('c0000000-0000-0000-0000-000000000001','chat-1')) = 'd0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('C17 unrouted thread resolves to nothing', NOT EXISTS (SELECT 1 FROM control.resolve_route('c0000000-0000-0000-0000-000000000001','chat-unknown')));
SELECT testkit.expect_error($q$SELECT * FROM control.thread_routes$q$, 'C18 capture cannot enumerate routes', '42501', 'permission denied');
SELECT testkit.expect_error($q$SELECT * FROM control.cases$q$, 'C19 capture cannot enumerate cases', '42501', 'permission denied');
RESET SESSION AUTHORIZATION;

\echo '--- relay writes processing state (as t_relay, service)'
SET SESSION AUTHORIZATION t_relay;
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000001');
INSERT INTO chat.threads (thread_id, case_id, engagement_id, route_id, connection_id, provider_thread_ref) VALUES
 ('91000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001','f0000000-0000-0000-0000-000000000001',
  '90000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001','chat-1');
INSERT INTO work.inbox (tenant_id, event_id, case_id, thread_id, kind, origin, capture_seq, text_sha256)
SELECT '10000000-0000-0000-0000-000000000001', ('ee000000-0000-0000-0000-00000000000' || i)::uuid, 'd0000000-0000-0000-0000-000000000001',
       '91000000-0000-0000-0000-000000000001','message_received','participant', i, sha256(convert_to('msg ' || i,'UTF8'))
  FROM generate_series(1,4) i;
INSERT INTO work.jobs (job_id, case_id, work_key, job_type, payload) VALUES
 ('70000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001','extract:ee1','extraction','{}');
SELECT testkit.expect_error($q$INSERT INTO work.jobs (job_id, case_id, work_key, job_type, payload) VALUES
  (gen_random_uuid(),'d0000000-0000-0000-0000-000000000004','extract:x','extraction','{}')$q$,
  'C20a service cannot write rows for a case other than its transaction context', '42501', 'row-level security');
SELECT testkit.ok('C20 relay writes threads, inbox and jobs for the routed case', (SELECT count(*) FROM work.inbox) = 4);
COMMIT;
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000004');
INSERT INTO work.jobs (job_id, case_id, work_key, job_type, payload) VALUES
 ('70000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000004','extract:sim1','extraction','{}');
COMMIT;
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000002');
SELECT testkit.expect_error($q$INSERT INTO chat.threads (thread_id, case_id, engagement_id, route_id, connection_id, provider_thread_ref) VALUES
  (gen_random_uuid(),'d0000000-0000-0000-0000-000000000002','f0000000-0000-0000-0000-000000000001','90000000-0000-0000-0000-000000000002',
   'c0000000-0000-0000-0000-000000000001','chat-2')$q$, 'D09 thread in case 2 cannot point at case 1 route', '23503', NULL);
SELECT testkit.expect_error($q$INSERT INTO work.inbox (tenant_id, event_id, case_id, thread_id, kind, origin, capture_seq) VALUES
  ('10000000-0000-0000-0000-000000000001',gen_random_uuid(),'d0000000-0000-0000-0000-000000000002','91000000-0000-0000-0000-000000000001',
   'message_received','participant',99)$q$, 'D10 inbox row in case 2 cannot use case 1 thread', '23503', NULL);
SELECT testkit.expect_error($q$INSERT INTO work.inbox (tenant_id, event_id, case_id, kind, origin, capture_seq) VALUES
  ('10000000-0000-0000-0000-000000000002',gen_random_uuid(),'d0000000-0000-0000-0000-000000000002','message_received','participant',98)$q$,
  'D11 inbox tenant must match the case tenant', '23503', NULL);
COMMIT;
RESET SESSION AUTHORIZATION;

\echo '--- C: worker job discovery and fencing (as t_worker)'
SET SESSION AUTHORIZATION t_worker;
SELECT testkit.ok('C21 worker sees no jobs by direct SELECT without a case context', (SELECT count(*) FROM work.jobs) = 0);
CREATE TEMP TABLE claim1 AS SELECT * FROM work.claim_job(ARRAY['extraction'], interval '0 seconds');
SELECT testkit.ok('C22 worker claims a job across cases through claim_job', (SELECT count(*) FROM claim1) = 1);
SELECT pg_sleep(0.05);
CREATE TEMP TABLE claim2 AS SELECT * FROM work.claim_job(ARRAY['extraction'], interval '2 minutes') WHERE job_id = (SELECT job_id FROM claim1);
CREATE TEMP TABLE claim3 AS SELECT * FROM work.claim_job(ARRAY['extraction'], interval '2 minutes');
SELECT testkit.ok('C23 expired lease is reclaimed with a new token and a higher attempt',
  (SELECT count(*) FROM claim2) + (SELECT count(*) FROM claim3) = 2
  AND NOT EXISTS (SELECT 1 FROM claim2 c2 JOIN claim1 c1 USING (job_id) WHERE c2.lease_token = c1.lease_token)
  AND EXISTS (SELECT 1 FROM (SELECT * FROM claim2 UNION ALL SELECT * FROM claim3) x JOIN claim1 c1 USING (job_id) WHERE x.attempts = 2));
SELECT testkit.ok('C24 no third claim while both leases are live', NOT EXISTS (SELECT 1 FROM work.claim_job(ARRAY['extraction'])));
CREATE TEMP TABLE j1 AS SELECT * FROM (SELECT * FROM claim2 UNION ALL SELECT * FROM claim3) x WHERE job_id = '70000000-0000-0000-0000-000000000001';
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000001');
SELECT testkit.expect_error(format($q$DO $d$ BEGIN
  INSERT INTO work.agent_runs (run_id, case_id, job_id, attempt, invocation_no, agent, model_name, model_location, prompt_version, schema_version)
  VALUES ('71000000-0000-0000-0000-0000000000ff','d0000000-0000-0000-0000-000000000001','70000000-0000-0000-0000-000000000001',1,1,'extraction','m','local','p1','s1');
  PERFORM work.complete_job('70000000-0000-0000-0000-000000000001', %L, 'COMPLETE');
END $d$ $q$, (SELECT lease_token FROM claim1)),
  'C25 stale worker (old token) fails the fence', 'CT409', 'lease lost');
SELECT testkit.ok('C26 ...and its business write was rolled back with it',
  NOT EXISTS (SELECT 1 FROM work.agent_runs WHERE run_id = '71000000-0000-0000-0000-0000000000ff'));
INSERT INTO work.agent_runs (run_id, case_id, job_id, attempt, invocation_no, agent, model_name, model_location, prompt_version, schema_version) VALUES
 ('71000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001','70000000-0000-0000-0000-000000000001',2,1,'extraction','m','local','p1','s1'),
 ('71000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000001','70000000-0000-0000-0000-000000000001',2,2,'extraction','m','local','p1','s1');
SELECT testkit.ok('I01 two agent invocations in one job attempt are both recorded', (SELECT count(*) FROM work.agent_runs) = 2);
SELECT testkit.expect_error($q$INSERT INTO work.agent_runs (run_id, case_id, job_id, attempt, invocation_no, agent, model_name, model_location, prompt_version, schema_version)
  VALUES (gen_random_uuid(),'d0000000-0000-0000-0000-000000000001','70000000-0000-0000-0000-000000000001',2,2,'extraction','m','local','p1','s1')$q$,
  'I02 replayed invocation number is not duplicated', '23505', 'agent_runs_job_id_attempt_invocation_no_key');
SELECT testkit.expect_error($q$INSERT INTO work.agent_runs (run_id, case_id, job_id, attempt, invocation_no, agent, model_name, model_location, prompt_version, schema_version)
  VALUES (gen_random_uuid(),'d0000000-0000-0000-0000-000000000001','70000000-0000-0000-0000-000000000001',2,3,'extraction','ext','external_approved','p1','s1')$q$,
  'I03 external model refused for a live case without tenant approval', 'CT403', 'external');
SELECT work.complete_job('70000000-0000-0000-0000-000000000001', (SELECT lease_token FROM j1), 'COMPLETE');
SELECT testkit.ok('C27 current lease holder completes', (SELECT status FROM work.jobs WHERE job_id = '70000000-0000-0000-0000-000000000001') = 'COMPLETE');
COMMIT;
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000004');
INSERT INTO work.agent_runs (run_id, case_id, job_id, attempt, invocation_no, agent, model_name, model_location, prompt_version, schema_version) VALUES
 (gen_random_uuid(),'d0000000-0000-0000-0000-000000000004','70000000-0000-0000-0000-000000000002',1,1,'extraction','ext','external_approved','p1','s1');
SELECT testkit.ok('I04 external model allowed on simulation workspace', true);
COMMIT;
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_api;
SELECT testkit.expect_error($q$SELECT * FROM work.claim_job(ARRAY['extraction'])$q$, 'C28 API role cannot claim jobs', '42501', 'permission denied');
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000001', NULL);
SELECT testkit.ok('D12 agent_runs invisible without a case context', (SELECT count(*) FROM work.agent_runs) = 0);
SELECT testkit.ok('D13 jobs invisible without a case context', (SELECT count(*) FROM work.jobs) = 0);
COMMIT;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000004','d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('C29 non-member sees nothing even with the case id set',
  (SELECT count(*) FROM control.cases WHERE case_id = 'd0000000-0000-0000-0000-000000000001') = 0
  AND (SELECT count(*) FROM chat.threads) = 0 AND (SELECT count(*) FROM work.agent_runs) = 0 AND (SELECT count(*) FROM audit.journal) = 0);
COMMIT;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000005','d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('C30 disabled member sees nothing', (SELECT count(*) FROM chat.threads) = 0 AND (SELECT count(*) FROM control.cases) = 0);
COMMIT;
BEGIN; SELECT testkit.ctx('b0000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('C31 other-tenant user sees nothing with case 1 id set', (SELECT count(*) FROM chat.threads) = 0 AND (SELECT count(*) FROM work.inbox) = 0);
COMMIT;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('C32 member sees case data with context', (SELECT count(*) FROM chat.threads) = 1 AND (SELECT count(*) FROM work.agent_runs) = 2);
SELECT testkit.expect_error($q$INSERT INTO intel.remarks (remark_id, case_id, target_kind, target_id, author_id, body) VALUES
  (gen_random_uuid(),'d0000000-0000-0000-0000-000000000001','case','d0000000-0000-0000-0000-000000000001','a0000000-0000-0000-0000-000000000001','spoof')$q$,
  'D14 reviewer/author must be the authenticated user', 'CT403', 'actor');
COMMIT;
RESET SESSION AUTHORIZATION;
