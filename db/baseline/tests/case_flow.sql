-- case_db rev 3 tests, part 2: staleness gate, dispatch state machine, pause/consent, intelligence rules, reports, cross-case.
-- Runs after case_authz.sql on the same database.
\set ON_ERROR_STOP 1
\set QUIET 1

\echo '--- G: proposal staleness gate (event IDs are canonical)'
SET SESSION AUTHORIZATION t_worker;
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000001');
INSERT INTO chat.summaries (summary_id, case_id, thread_id, covered_event_ids, summary_text) VALUES
 ('92000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001','91000000-0000-0000-0000-000000000001',
  ARRAY['ee000000-0000-0000-0000-000000000001']::uuid[],'Earlier: participant offered a part-time task.');
INSERT INTO chat.proposals (proposal_id, case_id, thread_id, engagement_id, action, reason_code, draft_text, draft_sha256,
  based_on_timeline_version, context_event_ids, summary_id, epoch, status, expires_at)
SELECT ('93000000-0000-0000-0000-00000000000' || n)::uuid, 'd0000000-0000-0000-0000-000000000001','91000000-0000-0000-0000-000000000001',
  'f0000000-0000-0000-0000-000000000001','draft','ask_payment_details', t, sha256(convert_to(t,'UTF8')), 2,
  ARRAY['ee000000-0000-0000-0000-000000000002']::uuid[], '92000000-0000-0000-0000-000000000001', 2, 'ALLOWED', now() + interval '10 minutes'
FROM (VALUES (1,'Which UPI ID should I use?'),(2,'Is there a website?'),(3,'Can you share the link again?')) v(n,t);
COMMIT;
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_disp;
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('G01 history covered by a summary does not make a proposal stale',
  chat.proposal_gate('93000000-0000-0000-0000-000000000001', ARRAY['ee000000-0000-0000-0000-000000000001','ee000000-0000-0000-0000-000000000002']::uuid[]) = 'OK');
SELECT testkit.ok('G02 an inbound event the model never saw -> UNSEEN_EVENT',
  chat.proposal_gate('93000000-0000-0000-0000-000000000001', ARRAY['ee000000-0000-0000-0000-000000000001','ee000000-0000-0000-0000-000000000002',
                                                                   'ee000000-0000-0000-0000-000000000003']::uuid[]) = 'UNSEEN_EVENT');
SELECT testkit.ok('G03 event in evidence_db but not yet relayed -> EVIDENCE_NOT_IN_CASE_DB',
  chat.proposal_gate('93000000-0000-0000-0000-000000000001', ARRAY['ee000000-0000-0000-0000-000000000002','ee000000-0000-0000-0000-0000000000ff']::uuid[]) = 'EVIDENCE_NOT_IN_CASE_DB');
COMMIT;

\echo '--- F: dispatch state machine (as t_disp)'
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000001');
INSERT INTO chat.dispatches (dispatch_id, action_id, case_id, thread_id, engagement_id, proposal_id, kind, origin, actor_user_id, content_text, content_sha256, epoch)
SELECT ('94000000-0000-0000-0000-00000000000' || n)::uuid, gen_random_uuid(), 'd0000000-0000-0000-0000-000000000001','91000000-0000-0000-0000-000000000001',
  'f0000000-0000-0000-0000-000000000001', p, 'chat_message', o, u, t, sha256(convert_to(t,'UTF8')), ep
FROM (VALUES (1,'93000000-0000-0000-0000-000000000001'::uuid,'ai',NULL::uuid,'Which UPI ID should I use?',2),
             (2,NULL,'investigator','a0000000-0000-0000-0000-000000000001'::uuid,'stale epoch message',1),
             (3,NULL,'investigator','a0000000-0000-0000-0000-000000000001'::uuid,'in flight during pause',2),
             (4,NULL,'investigator','a0000000-0000-0000-0000-000000000001'::uuid,'after pause',2),
             (5,'93000000-0000-0000-0000-000000000002'::uuid,'ai',NULL,'Is there a website?',2)) v(n,p,o,u,t,ep);
UPDATE chat.dispatches SET status = 'PREPARED';
SELECT testkit.expect_error($q$UPDATE chat.dispatches SET content_text = 'changed', content_sha256 = sha256(convert_to('changed','UTF8')) WHERE dispatch_id = '94000000-0000-0000-0000-000000000001'$q$,
  'F01 approved content is immutable', 'CT422', 'immutable');
SELECT testkit.expect_error($q$UPDATE chat.dispatches SET status = 'ACCEPTED' WHERE dispatch_id = '94000000-0000-0000-0000-000000000001'$q$,
  'F02 PREPARED -> ACCEPTED skips SUBMITTING', 'CT422', 'not allowed');
UPDATE chat.dispatches SET status = 'SUBMITTING', intent_event_id = gen_random_uuid(), lease_token = gen_random_uuid(), lease_until = now() + interval '1 minute'
 WHERE dispatch_id = '94000000-0000-0000-0000-000000000001';
SELECT testkit.ok('F03 AI send passes the gate: ACTIVE, current epoch, reply allowed', (SELECT status FROM chat.dispatches WHERE dispatch_id = '94000000-0000-0000-0000-000000000001') = 'SUBMITTING');
UPDATE chat.dispatches SET status = 'ACCEPTED', provider_message_ref = 'tg:101' WHERE dispatch_id = '94000000-0000-0000-0000-000000000001';
SELECT testkit.expect_error($q$UPDATE chat.dispatches SET status = 'SUBMITTING', intent_event_id = gen_random_uuid(), lease_token = gen_random_uuid(),
  lease_until = now() + interval '1 minute' WHERE dispatch_id = '94000000-0000-0000-0000-000000000002'$q$, 'F04 send authorized at an old epoch is refused', 'CT409', 'gate');
UPDATE chat.dispatches SET status = 'SUBMITTING', intent_event_id = gen_random_uuid(), lease_token = '95000000-0000-0000-0000-000000000003', lease_until = now() + interval '1 minute'
 WHERE dispatch_id = '94000000-0000-0000-0000-000000000003';
COMMIT;
RESET SESSION AUTHORIZATION;

\echo '--- F: pause while a send is in flight'
SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('F05 member pauses: PAUSING while a send is SUBMITTING',
  (SELECT mode FROM control.engagement_command('f0000000-0000-0000-0000-000000000001','pause',2,'k-p1',sha256('\x03'::bytea))) = 'PAUSING');
COMMIT;
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_disp;
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000001');
SELECT testkit.expect_error($q$UPDATE chat.dispatches SET status = 'SUBMITTING', intent_event_id = gen_random_uuid(), lease_token = gen_random_uuid(),
  lease_until = now() + interval '1 minute' WHERE dispatch_id = '94000000-0000-0000-0000-000000000004'$q$, 'F06 no new send reaches SUBMITTING after the pause barrier', 'CT409', 'gate');
SELECT testkit.ok('G04 gate reports EPOCH_CHANGED for proposals made before the pause',
  chat.proposal_gate('93000000-0000-0000-0000-000000000002', ARRAY['ee000000-0000-0000-0000-000000000002']::uuid[]) = 'EPOCH_CHANGED');
UPDATE chat.dispatches SET status = 'ACCEPTED', provider_message_ref = 'tg:102' WHERE dispatch_id = '94000000-0000-0000-0000-000000000003' AND lease_token = '95000000-0000-0000-0000-000000000003';
SELECT testkit.ok('F07 the send already in flight may still land (documented guarantee)', (SELECT status FROM chat.dispatches WHERE dispatch_id = '94000000-0000-0000-0000-000000000003') = 'ACCEPTED');
SELECT testkit.ok('F08 PAUSING -> PAUSED once nothing is SUBMITTING', control.complete_pause('f0000000-0000-0000-0000-000000000001') = 'PAUSED');
COMMIT;
RESET SESSION AUTHORIZATION;

\echo '--- F: takeover, expired lease, UNKNOWN and reconciliation'
SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('F09 takeover from PAUSED -> MANUAL',
  (SELECT mode FROM control.engagement_command('f0000000-0000-0000-0000-000000000001','takeover',3,'k-t1',sha256('\x04'::bytea))) = 'MANUAL');
COMMIT;
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_worker;
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000001');
INSERT INTO chat.proposals (proposal_id, case_id, thread_id, engagement_id, action, reason_code, draft_text, draft_sha256,
  based_on_timeline_version, context_event_ids, epoch, status, expires_at) VALUES
 ('93000000-0000-0000-0000-000000000009','d0000000-0000-0000-0000-000000000001','91000000-0000-0000-0000-000000000001','f0000000-0000-0000-0000-000000000001',
  'draft','x','ai during manual',sha256(convert_to('ai during manual','UTF8')),2,ARRAY['ee000000-0000-0000-0000-000000000002']::uuid[],4,'ALLOWED',now()+interval '10 minutes');
COMMIT;
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_disp;
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000001');
INSERT INTO chat.dispatches (dispatch_id, action_id, case_id, thread_id, engagement_id, proposal_id, kind, origin, actor_user_id, content_text, content_sha256, epoch) VALUES
 ('94000000-0000-0000-0000-000000000006',gen_random_uuid(),'d0000000-0000-0000-0000-000000000001','91000000-0000-0000-0000-000000000001','f0000000-0000-0000-0000-000000000001',
  NULL,'chat_message','investigator','a0000000-0000-0000-0000-000000000001','manual message',sha256(convert_to('manual message','UTF8')),4),
 ('94000000-0000-0000-0000-000000000007',gen_random_uuid(),'d0000000-0000-0000-0000-000000000001','91000000-0000-0000-0000-000000000001','f0000000-0000-0000-0000-000000000001',
  '93000000-0000-0000-0000-000000000009','chat_message','ai',NULL,'ai during manual',sha256(convert_to('ai during manual','UTF8')),4);
UPDATE chat.dispatches SET status = 'PREPARED' WHERE dispatch_id IN ('94000000-0000-0000-0000-000000000006','94000000-0000-0000-0000-000000000007');
SELECT testkit.expect_error($q$UPDATE chat.dispatches SET status = 'SUBMITTING', intent_event_id = gen_random_uuid(), lease_token = gen_random_uuid(),
  lease_until = now() + interval '1 minute' WHERE dispatch_id = '94000000-0000-0000-0000-000000000007'$q$, 'F10 AI send refused in MANUAL mode', 'CT409', 'gate');
UPDATE chat.dispatches SET status = 'SUBMITTING', intent_event_id = gen_random_uuid(), lease_token = '95000000-0000-0000-0000-000000000006',
  lease_until = clock_timestamp() + interval '200 milliseconds' WHERE dispatch_id = '94000000-0000-0000-0000-000000000006';
SELECT testkit.ok('F11 investigator send allowed in MANUAL mode', true);
COMMIT;
SELECT pg_sleep(0.4);   -- dispatcher "suspended" past its lease
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000001');
SELECT testkit.expect_error($q$UPDATE chat.dispatches SET status = 'ACCEPTED' WHERE dispatch_id = '94000000-0000-0000-0000-000000000006'$q$,
  'F12 resumed dispatcher cannot record an outcome after its lease expired', 'CT409', 'lease expired');
COMMIT;
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_worker;
SELECT testkit.ok('F13 reaper (worker role, no case context) moves the abandoned send to UNKNOWN', chat.reap_abandoned_dispatches(interval '0 seconds') = 1);
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('F14 thread is held after an UNKNOWN outcome', (SELECT automation_hold FROM chat.threads WHERE thread_id = '91000000-0000-0000-0000-000000000001'));
SELECT testkit.expect_error($q$UPDATE chat.dispatches SET status = 'ACCEPTED' WHERE dispatch_id = '94000000-0000-0000-0000-000000000006'$q$,
  'F15 UNKNOWN cannot be resolved without a named reconciler', 'CT403', 'reconcil');
SELECT testkit.expect_error($q$UPDATE chat.dispatches SET status = 'ACCEPTED', reconciled_by = 'a0000000-0000-0000-0000-000000000001' WHERE dispatch_id = '94000000-0000-0000-0000-000000000006'$q$,
  'F16 reconciler must be the authenticated user', 'CT403', 'reconcil');
UPDATE chat.dispatches SET status = 'ACCEPTED', reconciled_by = 'a0000000-0000-0000-0000-000000000002', reconcile_note = 'seen in provider chat history'
 WHERE dispatch_id = '94000000-0000-0000-0000-000000000006';
SELECT testkit.ok('F17 investigator reconciles UNKNOWN -> ACCEPTED after checking the provider', true);
COMMIT;

\echo '--- F: consent revocation'
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000003','d0000000-0000-0000-0000-000000000001');
SELECT testkit.expect_error($q$SELECT control.revoke_consent('e0000000-0000-0000-0000-000000000001','x')$q$, 'F18 viewer cannot record consent revocation', 'CT403', NULL);
COMMIT;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('F19 consent revocation terminates the engagement', control.revoke_consent('e0000000-0000-0000-0000-000000000001','participant withdrew') = 1);
SELECT testkit.ok('F20 engagement TERMINATED and route revoked',
  (SELECT mode FROM control.engagements) = 'TERMINATED' AND (SELECT bool_and(status = 'revoked') FROM control.thread_routes));
COMMIT;
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_cap;
SELECT testkit.ok('F21 capture no longer resolves the revoked route', NOT EXISTS (SELECT 1 FROM control.resolve_route('c0000000-0000-0000-0000-000000000001','chat-1')));
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_disp;
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000001');
INSERT INTO chat.dispatches (dispatch_id, action_id, case_id, thread_id, engagement_id, kind, origin, actor_user_id, content_text, content_sha256, epoch) VALUES
 ('94000000-0000-0000-0000-000000000008',gen_random_uuid(),'d0000000-0000-0000-0000-000000000001','91000000-0000-0000-0000-000000000001','f0000000-0000-0000-0000-000000000001',
  'chat_message','investigator','a0000000-0000-0000-0000-000000000001','after consent revoked',sha256(convert_to('after consent revoked','UTF8')),5);
UPDATE chat.dispatches SET status = 'PREPARED' WHERE dispatch_id = '94000000-0000-0000-0000-000000000008';
SELECT testkit.expect_error($q$UPDATE chat.dispatches SET status = 'SUBMITTING', intent_event_id = gen_random_uuid(), lease_token = gen_random_uuid(),
  lease_until = now() + interval '1 minute' WHERE dispatch_id = '94000000-0000-0000-0000-000000000008'$q$, 'F22 no send after consent revocation, even by an investigator', 'CT409', 'gate');
COMMIT;
RESET SESSION AUTHORIZATION;

\echo '--- H: intelligence rules (as t_worker)'
SET SESSION AUTHORIZATION t_worker;
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000001');
INSERT INTO chat.accounts (account_id, case_id, provider, connection_id, provider_account_ref, kind) VALUES
 ('96000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001','telegram','c0000000-0000-0000-0000-000000000001','tg:111','participant'),
 ('96000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000001','telegram','c0000000-0000-0000-0000-000000000001','tg:222','participant');
INSERT INTO intel.extractions (extraction_id, case_id, event_id, event_revision, text_sha256, processor_version, state) VALUES
 ('97000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001','ee000000-0000-0000-0000-000000000001',1,sha256(convert_to('msg 1','UTF8')),'ext-1','COMPLETE');
SELECT testkit.expect_error($q$DO $d$ BEGIN
  INSERT INTO intel.observations (observation_id, case_id, extraction_id, origin, obs_type, raw_value, normalized_value, claim_type, polarity, speaker_role)
  VALUES (gen_random_uuid(),'d0000000-0000-0000-0000-000000000001','97000000-0000-0000-0000-000000000001','extracted','upi_id','a@b','a@b','claimed','affirmed','participant');
  SET CONSTRAINTS ALL IMMEDIATE; END $d$$q$, 'H01 extracted observation without a source span', 'CT422', 'no source');
SELECT testkit.expect_error($q$DO $d$ DECLARE o uuid := gen_random_uuid(); BEGIN
  INSERT INTO intel.observations (observation_id, case_id, extraction_id, origin, obs_type, raw_value, normalized_value, claim_type, polarity, speaker_role)
  VALUES (o,'d0000000-0000-0000-0000-000000000001','97000000-0000-0000-0000-000000000001','extracted','upi_id','a@b','a@b','claimed','affirmed','participant');
  INSERT INTO intel.observation_sources (case_id, observation_id, event_id, text_sha256, start_cp, end_cp, excerpt)
  VALUES ('d0000000-0000-0000-0000-000000000001',o,'ee000000-0000-0000-0000-000000000001',sha256(convert_to('other revision','UTF8')),0,3,'a@b');
  SET CONSTRAINTS ALL IMMEDIATE; END $d$$q$, 'H02 source pointing at a different text revision', 'CT422', 'revision');
-- valid observations: affirmed first-party, hypothetical, quoted third party
INSERT INTO intel.observations (observation_id, case_id, extraction_id, origin, obs_type, raw_value, normalized_value, claim_type, polarity, speaker_role, about_account_id)
VALUES ('98000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001','97000000-0000-0000-0000-000000000001','extracted','upi_id','Scam@OKBank','scam@okbank','claimed','affirmed','participant','96000000-0000-0000-0000-000000000001'),
       ('98000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000001','97000000-0000-0000-0000-000000000001','extracted','upi_id','scam@okbank','scam@okbank','claimed','hypothetical','participant','96000000-0000-0000-0000-000000000002'),
       ('98000000-0000-0000-0000-000000000003','d0000000-0000-0000-0000-000000000001','97000000-0000-0000-0000-000000000001','extracted','upi_id','scam@okbank','scam@okbank','claimed','affirmed','quoted_third_party','96000000-0000-0000-0000-000000000002'),
       ('98000000-0000-0000-0000-000000000004','d0000000-0000-0000-0000-000000000001','97000000-0000-0000-0000-000000000001','extracted','upi_id','scam@okbank','scam@okbank','claimed','affirmed','participant','96000000-0000-0000-0000-000000000002');
INSERT INTO intel.observation_sources (case_id, observation_id, event_id, text_sha256, start_cp, end_cp, excerpt)
SELECT 'd0000000-0000-0000-0000-000000000001', o, 'ee000000-0000-0000-0000-000000000001', sha256(convert_to('msg 1','UTF8')), 0, 5, 'msg 1'
  FROM unnest(ARRAY['98000000-0000-0000-0000-000000000001','98000000-0000-0000-0000-000000000002','98000000-0000-0000-0000-000000000003','98000000-0000-0000-0000-000000000004']::uuid[]) o;
SET CONSTRAINTS ALL IMMEDIATE;
SELECT testkit.ok('H03 observations with matching source spans accepted', (SELECT count(*) FROM intel.observations) = 4);
SET CONSTRAINTS ALL DEFERRED;
INSERT INTO intel.links (link_id, case_id, account_a, account_b, relation_type, basis_type, basis_value) VALUES
 ('99000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001','96000000-0000-0000-0000-000000000001','96000000-0000-0000-0000-000000000002','shared_payment_identifier','upi_id','scam@okbank'),
 ('99000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000001','96000000-0000-0000-0000-000000000001','96000000-0000-0000-0000-000000000002','similar_identifier','upi_id','scam@okbank~scarn@okbank');
INSERT INTO intel.link_versions (case_id, link_id, revision, rule_version, strength) VALUES
 ('d0000000-0000-0000-0000-000000000001','99000000-0000-0000-0000-000000000001',1,'r1','exact'),
 ('d0000000-0000-0000-0000-000000000001','99000000-0000-0000-0000-000000000002',1,'r1','weak');
SELECT testkit.ok('H04 weak strength allowed for a similarity link', true);
SELECT testkit.expect_error($q$INSERT INTO intel.link_versions (case_id, link_id, revision, rule_version, strength) VALUES
  ('d0000000-0000-0000-0000-000000000001','99000000-0000-0000-0000-000000000001',2,'r1','weak')$q$, 'H05 weak similarity cannot back a shared-payment link', 'CT422', 'weak');
SELECT testkit.expect_error($q$INSERT INTO intel.link_support VALUES ('d0000000-0000-0000-0000-000000000001','99000000-0000-0000-0000-000000000001',1,'98000000-0000-0000-0000-000000000002','supports')$q$,
  'H06 hypothetical mention cannot support a shared-payment claim', 'CT422', 'first-party');
SELECT testkit.expect_error($q$INSERT INTO intel.link_support VALUES ('d0000000-0000-0000-0000-000000000001','99000000-0000-0000-0000-000000000001',1,'98000000-0000-0000-0000-000000000003','supports')$q$,
  'H07 quoted third-party statement cannot support it either', 'CT422', 'first-party');
INSERT INTO intel.link_support VALUES ('d0000000-0000-0000-0000-000000000001','99000000-0000-0000-0000-000000000001',1,'98000000-0000-0000-0000-000000000001','supports'),
                                      ('d0000000-0000-0000-0000-000000000001','99000000-0000-0000-0000-000000000001',1,'98000000-0000-0000-0000-000000000004','supports');
COMMIT;
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000002');
SELECT testkit.expect_error($q$INSERT INTO intel.observations (observation_id, case_id, extraction_id, origin, obs_type, raw_value, claim_type, polarity, speaker_role)
  VALUES (gen_random_uuid(),'d0000000-0000-0000-0000-000000000002','97000000-0000-0000-0000-000000000001','extracted','upi_id','x','claimed','affirmed','participant')$q$,
  'D15 observation in case 2 cannot cite a case 1 extraction', '23503', NULL);
COMMIT;
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001');
UPDATE intel.observations SET review_state = 'REJECTED' WHERE observation_id = '98000000-0000-0000-0000-000000000004';
SELECT testkit.expect_error($q$UPDATE intel.link_versions SET status = 'ACCEPTED' WHERE link_id = '99000000-0000-0000-0000-000000000001'$q$,
  'H08 link cannot be accepted while any support is rejected', 'CT422', 'rejected');
SELECT testkit.ok('H09 no identity relation type exists (shared indicator is never ownership)',
  NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname LIKE 'links_relation_type%' AND pg_get_constraintdef(oid) ~ '(same_person|identity|same_individual)'));
COMMIT;
RESET SESSION AUTHORIZATION;

\echo '--- J: snapshots and reports'
SET SESSION AUTHORIZATION t_worker;
BEGIN; SELECT testkit.ctx(NULL,'d0000000-0000-0000-0000-000000000001');
INSERT INTO reports.snapshots (snapshot_id, case_id, inputs_frozen_at, input_count, rule_version, created_by) VALUES
 ('9a000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001',now(),2,'r1','a0000000-0000-0000-0000-000000000001'),
 ('9a000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000001',now(),2,'r1','a0000000-0000-0000-0000-000000000001'),
 ('9a000000-0000-0000-0000-000000000003','d0000000-0000-0000-0000-000000000001',now(),1,'r1','a0000000-0000-0000-0000-000000000001');
INSERT INTO reports.snapshot_inputs (case_id, snapshot_id, event_id, text_sha256, in_case_db, extraction_state, extraction_id) VALUES
 ('d0000000-0000-0000-0000-000000000001','9a000000-0000-0000-0000-000000000001','ee000000-0000-0000-0000-000000000001',NULL,true,'COMPLETE','97000000-0000-0000-0000-000000000001'),
 ('d0000000-0000-0000-0000-000000000001','9a000000-0000-0000-0000-000000000001','ee000000-0000-0000-0000-000000000002',NULL,true,'PENDING',NULL),
 ('d0000000-0000-0000-0000-000000000001','9a000000-0000-0000-0000-000000000002','ee000000-0000-0000-0000-000000000001',NULL,true,'COMPLETE','97000000-0000-0000-0000-000000000001'),
 ('d0000000-0000-0000-0000-000000000001','9a000000-0000-0000-0000-000000000003','ee000000-0000-0000-0000-000000000001',NULL,true,'COMPLETE','97000000-0000-0000-0000-000000000001');
INSERT INTO reports.snapshot_items (case_id, snapshot_id, item_kind, item_id, item_revision) VALUES
 ('d0000000-0000-0000-0000-000000000001','9a000000-0000-0000-0000-000000000003','observation','98000000-0000-0000-0000-000000000001',0),
 ('d0000000-0000-0000-0000-000000000001','9a000000-0000-0000-0000-000000000003','link_version','99000000-0000-0000-0000-000000000002',1),
 ('d0000000-0000-0000-0000-000000000001','9a000000-0000-0000-0000-000000000003','agent_run','71000000-0000-0000-0000-000000000001',0);
UPDATE reports.snapshots SET status = 'READY' WHERE snapshot_id = '9a000000-0000-0000-0000-000000000001';
SELECT testkit.ok('J01 READY computes coverage_complete = false when an extraction is pending',
  (SELECT coverage_complete FROM reports.snapshots WHERE snapshot_id = '9a000000-0000-0000-0000-000000000001') IS FALSE);
SELECT testkit.expect_error($q$UPDATE reports.snapshots SET status = 'READY' WHERE snapshot_id = '9a000000-0000-0000-0000-000000000002'$q$,
  'J02 READY refused when stored inputs differ from the declared count', 'CT422', 'inputs');
SELECT testkit.expect_error($q$UPDATE reports.snapshots SET coverage_complete = true WHERE snapshot_id = '9a000000-0000-0000-0000-000000000001'$q$,
  'J03 coverage cannot be set by the caller', 'CT422', 'computed');
SELECT testkit.expect_error($q$INSERT INTO reports.snapshot_inputs (case_id, snapshot_id, event_id, in_case_db, extraction_state) VALUES
  ('d0000000-0000-0000-0000-000000000001','9a000000-0000-0000-0000-000000000001','ee000000-0000-0000-0000-000000000003',true,'NOT_APPLICABLE')$q$,
  'J04 snapshot membership frozen after READY (no silent rewrite)', 'CT422', 'frozen');
SELECT testkit.expect_error($q$INSERT INTO reports.report_versions (report_id, case_id, snapshot_id, version, kind) VALUES
  (gen_random_uuid(),'d0000000-0000-0000-0000-000000000001','9a000000-0000-0000-0000-000000000001',1,'final')$q$,
  'J05 final report refused on incomplete coverage', 'CT422', 'coverage');
INSERT INTO reports.report_versions (report_id, case_id, snapshot_id, version, kind) VALUES
 ('9b000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001','9a000000-0000-0000-0000-000000000001',1,'partial_preview');
SELECT testkit.ok('J06 partial preview allowed on incomplete coverage', true);
UPDATE reports.snapshots SET status = 'READY' WHERE snapshot_id = '9a000000-0000-0000-0000-000000000003';
INSERT INTO reports.report_versions (report_id, case_id, snapshot_id, version, kind) VALUES
 ('9b000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000001','9a000000-0000-0000-0000-000000000003',1,'final');
SELECT testkit.ok('J07 final report allowed on complete coverage', true);
COMMIT;
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001');
SELECT testkit.expect_error($q$UPDATE reports.report_versions SET released_by = 'a0000000-0000-0000-0000-000000000001', released_at = now() WHERE report_id = '9b000000-0000-0000-0000-000000000002'$q$,
  'J08 release refused without rendered reference and digest', '23514', 'report_versions_check1');
SELECT testkit.expect_error($q$UPDATE reports.report_versions SET released_by = 'a0000000-0000-0000-0000-000000000001', released_at = now(),
  rendered_ref = 'obj://r1.pdf', content_sha256 = sha256('\x01'::bytea) WHERE report_id = '9b000000-0000-0000-0000-000000000001'$q$,
  'J09 a partial preview can never be released', '23514', 'report_versions_check');
UPDATE reports.report_versions SET released_by = 'a0000000-0000-0000-0000-000000000001', released_at = now(), rendered_ref = 'obj://r2.pdf', content_sha256 = sha256('\x02'::bytea)
 WHERE report_id = '9b000000-0000-0000-0000-000000000002';
SELECT testkit.expect_error($q$UPDATE reports.report_versions SET rendered_ref = 'obj://other.pdf' WHERE report_id = '9b000000-0000-0000-0000-000000000002'$q$,
  'J10 released report is immutable', '42501', 'immutable');
INSERT INTO reports.exports (export_id, case_id, report_id, format, file_ref, sha256, byte_length, exported_by) VALUES
 (gen_random_uuid(),'d0000000-0000-0000-0000-000000000001','9b000000-0000-0000-0000-000000000002','evidence_zip','obj://e.zip',sha256('\x03'::bytea),1,'a0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('J11 export digest stored outside the ZIP', true);
SELECT testkit.ok('J12 released snapshot pins observation, link revision and agent run', (SELECT count(*) FROM reports.snapshot_items WHERE snapshot_id = '9a000000-0000-0000-0000-000000000003') = 3);
COMMIT;
RESET SESSION AUTHORIZATION;

\echo '--- H/B(g)(4): cross-case matches (exact vs weak; scoped to cases the caller may open)'
SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000004','d0000000-0000-0000-0000-000000000002');
INSERT INTO control.case_leads (lead_id, case_id, kind, value, normalized_value, origin, source_ref, created_by)
VALUES ('9c000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000002','upi_id','scam@okbank','scam@okbank','historical','NCRP-123','a0000000-0000-0000-0000-000000000004');
SELECT testkit.expect_error($q$INSERT INTO control.case_leads (lead_id, case_id, kind, value, origin, created_by) VALUES
  (gen_random_uuid(),'d0000000-0000-0000-0000-000000000002','upi_id','x','historical','a0000000-0000-0000-0000-000000000004')$q$,
  'H10 historical record must carry its provenance', '23514', 'case_leads_check');
COMMIT;
RESET SESSION AUTHORIZATION;
-- historical observations are written by the import job; seeded directly here
INSERT INTO intel.observations (observation_id, case_id, lead_id, origin, obs_type, raw_value, normalized_value, claim_type, polarity, speaker_role, review_state) VALUES
 ('98000000-0000-0000-0000-000000000011','d0000000-0000-0000-0000-000000000002','9c000000-0000-0000-0000-000000000001','historical','upi_id','scam@okbank','scam@okbank','observed','affirmed','unknown','ACCEPTED'),
 ('98000000-0000-0000-0000-000000000012','d0000000-0000-0000-0000-000000000002','9c000000-0000-0000-0000-000000000001','historical','upi_id','scam@okbanc','scam@okbanc','observed','affirmed','unknown','ACCEPTED');
SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('X01 investigator without access to case 2 sees no cross-case match',
  NOT EXISTS (SELECT 1 FROM intel.cross_case_matches('98000000-0000-0000-0000-000000000001')));
COMMIT;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000006','d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('X02 supervisor sees the exact match and the weak match, labelled separately',
  (SELECT array_agg(strength ORDER BY strength) FROM intel.cross_case_matches('98000000-0000-0000-0000-000000000001', 0.5)) = ARRAY['exact','weak']);
COMMIT;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000004','d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('X03 non-member of the source case gets nothing', NOT EXISTS (SELECT 1 FROM intel.cross_case_matches('98000000-0000-0000-0000-000000000001')));
COMMIT;
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001');
SELECT control.revoke_membership('d0000000-0000-0000-0000-000000000001','a0000000-0000-0000-0000-000000000002');
COMMIT;
BEGIN; SELECT testkit.ctx('a0000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('C33 revoked member loses access immediately', (SELECT count(*) FROM chat.threads) = 0 AND (SELECT count(*) FROM control.cases) = 0);
COMMIT;
RESET SESSION AUTHORIZATION;
SELECT testkit.ok('C34 audit journal recorded case, membership and engagement actions',
  (SELECT count(DISTINCT action) FROM audit.journal) >= 6);
