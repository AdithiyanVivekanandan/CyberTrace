-- evidence_db rev 3 tests. Run as superuser on a fresh database after 001 + testkit.sql.
-- Runtime steps switch identity with SET SESSION AUTHORIZATION, so session_user and current_user are the runtime login role.
\set ON_ERROR_STOP 1
\set QUIET 1

-- fixtures helpers (invoker rights: they run with the privileges of whoever calls them)
CREATE OR REPLACE FUNCTION testkit.receipt(id uuid, tenant uuid, conn uuid, body text, form text DEFAULT 'original', wrapper bytea DEFAULT NULL)
RETURNS void LANGUAGE sql AS $$
  INSERT INTO capture.receipts (receipt_id, tenant_id, connection_id, provider, environment, auth_method, media_type,
    evidence_form, raw_bytes, wrapper_sha256, byte_length, sha256, collector_version)
  VALUES (id, tenant, conn, 'telegram', 'authorized_test', 'telegram_secret_token', 'application/json',
    form, convert_to(body,'UTF8'), wrapper, octet_length(convert_to(body,'UTF8')), sha256(convert_to(body,'UTF8')), 'cap-0.3');
$$;
CREATE OR REPLACE FUNCTION testkit.event(id uuid, tenant uuid, rid uuid, conn uuid, pev text, txt text, elem text, case_id uuid,
                                         kind text DEFAULT 'message_received', rev int DEFAULT 1)
RETURNS void LANGUAGE sql AS $$
  INSERT INTO capture.events (event_id, tenant_id, first_receipt_id, element_path, element_sha256, provider, connection_id, kind,
    provider_event_id, revision, provider_thread_ref, provider_message_ref, direction, origin, route_id, case_id,
    canonical_text, text_sha256, decoder_version)
  VALUES (id, tenant, rid, '/message', sha256(convert_to(elem,'UTF8')), 'telegram', conn, kind, pev, rev, 'chat-1', 'msg-' || pev,
    'inbound', 'participant', CASE WHEN case_id IS NULL THEN NULL ELSE '90000000-0000-0000-0000-000000000001'::uuid END, case_id,
    txt, sha256(convert_to(txt,'UTF8')), 'tg-dec-3');
$$;
CREATE OR REPLACE FUNCTION testkit.link(rid uuid, path text, eid uuid, tenant uuid, conn uuid, elem text) RETURNS boolean LANGUAGE sql AS $$
  INSERT INTO capture.receipt_events (receipt_id, element_path, event_id, tenant_id, provider, connection_id, element_sha256, same_bytes)
  VALUES (rid, path, eid, tenant, 'telegram', conn, sha256(convert_to(elem,'UTF8')), false) RETURNING same_bytes;
$$;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA testkit TO PUBLIC;

\echo '--- E: capture writes (as t_capture)'
SET SESSION AUTHORIZATION t_capture;
SELECT testkit.receipt('a1000000-0000-0000-0000-000000000001','10000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001','{"update_id":1}');
SELECT testkit.event('e1000000-0000-0000-0000-000000000001','10000000-0000-0000-0000-000000000001','a1000000-0000-0000-0000-000000000001',
  'c0000000-0000-0000-0000-000000000001','1','Pay to scam@okbank now','{"m":1}','d0000000-0000-0000-0000-000000000001');
SELECT testkit.ok('E01 receipt+event+link accepted for a routed single-case delivery; same_bytes computed true',
  testkit.link('a1000000-0000-0000-0000-000000000001','/message','e1000000-0000-0000-0000-000000000001',
               '10000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001','{"m":1}'));

SELECT testkit.expect_error($q$INSERT INTO capture.receipts (receipt_id, tenant_id, connection_id, provider, environment, auth_method, media_type,
  raw_bytes, byte_length, sha256, collector_version) VALUES (gen_random_uuid(),'10000000-0000-0000-0000-000000000001',
  'c0000000-0000-0000-0000-000000000001','telegram','authorized_test','x','application/json',convert_to('abc','UTF8'),3,sha256(convert_to('abd','UTF8')),'c')$q$,
  'E02 receipt with wrong digest', '23514', 'receipts_digest_ck');
SELECT testkit.expect_error($q$INSERT INTO capture.receipts (receipt_id, tenant_id, connection_id, provider, environment, auth_method, media_type,
  raw_bytes, byte_length, sha256, collector_version) VALUES (gen_random_uuid(),'10000000-0000-0000-0000-000000000001',
  'c0000000-0000-0000-0000-000000000001','telegram','authorized_test','x','application/json',convert_to('abc','UTF8'),3,NULL,'c')$q$,
  'E03 receipt with missing digest', '23502', 'sha256');
SELECT testkit.expect_error($q$SELECT testkit.receipt(gen_random_uuid(),'10000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001','{}','filtered_projection',NULL)$q$,
  'E04 projection without wrapper digest', '23514', 'receipts_form_ck');
SELECT testkit.expect_error($q$SELECT testkit.event(gen_random_uuid(),'10000000-0000-0000-0000-000000000002','a1000000-0000-0000-0000-000000000001',
  'c0000000-0000-0000-0000-000000000001','99','x','{"m":99}',NULL)$q$,
  'E05 event whose tenant disagrees with its receipt', '23503', 'events_receipt_fk');
SELECT testkit.expect_error($q$SELECT testkit.event(gen_random_uuid(),'10000000-0000-0000-0000-000000000001','a1000000-0000-0000-0000-000000000001',
  'c0000000-0000-0000-0000-000000000009','98','x','{"m":98}',NULL)$q$,
  'E06 event whose connection disagrees with its receipt', '23503', 'events_receipt_fk');
SELECT testkit.expect_error($q$INSERT INTO capture.events (event_id, tenant_id, first_receipt_id, element_path, element_sha256, provider, connection_id, kind,
  provider_event_id, direction, origin, canonical_text, text_sha256, decoder_version) VALUES (gen_random_uuid(),'10000000-0000-0000-0000-000000000001',
  'a1000000-0000-0000-0000-000000000001','/m',sha256('\x00'::bytea),'telegram','c0000000-0000-0000-0000-000000000001','message_received','97','inbound',
  'participant','hello',NULL,'d')$q$, 'E07 text without text digest', '23514', 'events_text_digest_ck');
SELECT testkit.expect_error($q$SELECT testkit.event(gen_random_uuid(),'10000000-0000-0000-0000-000000000001','a1000000-0000-0000-0000-000000000001',
  'c0000000-0000-0000-0000-000000000001','1','Pay to scam@okbank now','{"m":1}',NULL)$q$,
  'E08 duplicate logical event does not overwrite', '23505', 'events_key_uq');

-- second delivery of the same event: identical bytes vs conflicting bytes
SELECT testkit.receipt('a1000000-0000-0000-0000-000000000002','10000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001','{"update_id":1,"retry":1}');
SELECT testkit.ok('E09 redelivery with identical element bytes -> same_bytes true',
  testkit.link('a1000000-0000-0000-0000-000000000002','/message','e1000000-0000-0000-0000-000000000001','10000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001','{"m":1}'));
SELECT testkit.receipt('a1000000-0000-0000-0000-000000000003','10000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001','{"update_id":1,"retry":2}');
SELECT testkit.ok('E10 redelivery with different element bytes -> same_bytes false (conflict kept, distinguishable)',
  NOT testkit.link('a1000000-0000-0000-0000-000000000003','/message','e1000000-0000-0000-0000-000000000001','10000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001','{"m":"changed"}'));

-- an edit appends a new revision
SELECT testkit.receipt('a1000000-0000-0000-0000-000000000004','10000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001','{"edited":1}');
SELECT testkit.event('e1000000-0000-0000-0000-000000000002','10000000-0000-0000-0000-000000000001','a1000000-0000-0000-0000-000000000004',
  'c0000000-0000-0000-0000-000000000001','1','Pay to scam2@okbank now','{"m":1,"e":1}','d0000000-0000-0000-0000-000000000001','message_edited',2);
SELECT testkit.ok('E11 edit stored as a new revision; original revision unchanged',
  (SELECT count(*) FROM capture.events WHERE provider_event_id = '1') = 2);
SELECT testkit.expect_error($q$UPDATE capture.receipts SET media_type = 'x'$q$, 'E12 capture role cannot update originals', '42501', 'permission denied');
SELECT testkit.expect_error($q$INSERT INTO capture.artifacts (artifact_id, event_id, kind, state, storage_ref) VALUES
  (gen_random_uuid(),'e1000000-0000-0000-0000-000000000001','image','complete','obj://x')$q$,
  'E13 stored artifact without digest', '23514', 'artifacts_ref_digest_ck');

-- mixed batch: one receipt carrying events of two different cases
SELECT testkit.receipt('a1000000-0000-0000-0000-000000000005','10000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001','{"batch":[1,2]}');
SELECT testkit.event('e1000000-0000-0000-0000-000000000003','10000000-0000-0000-0000-000000000001','a1000000-0000-0000-0000-000000000005',
  'c0000000-0000-0000-0000-000000000001','3','case one text','{"b":1}','d0000000-0000-0000-0000-000000000001');
SELECT testkit.event('e1000000-0000-0000-0000-000000000004','10000000-0000-0000-0000-000000000001','a1000000-0000-0000-0000-000000000005',
  'c0000000-0000-0000-0000-000000000001','4','case two text','{"b":2}','d0000000-0000-0000-0000-000000000002');
SELECT testkit.receipt('a1000000-0000-0000-0000-000000000006','10000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001',
  '{"filtered":true}','filtered_projection', sha256(convert_to('{"full wrapper"}','UTF8')));
SELECT testkit.ok('E14 projection receipt accepted with a distinct wrapper digest', true);
RESET SESSION AUTHORIZATION;

\echo '--- E: append-only for the owner too'
SELECT testkit.expect_error($q$UPDATE capture.events SET canonical_text = 'x', text_sha256 = sha256(convert_to('x','UTF8'))$q$, 'E15 owner update blocked by trigger', '42501', 'append-only');
SELECT testkit.expect_error($q$DELETE FROM capture.receipts$q$, 'E16 owner delete blocked', '42501', 'append-only');
SELECT testkit.expect_error($q$TRUNCATE capture.manifest$q$, 'E17 owner truncate blocked', '42501', 'append-only');

\echo '--- E: manifest (as t_seal)'
SET SESSION AUTHORIZATION t_seal;
SELECT testkit.ok('E21 verifier reports unsealed receipts and events before sealing',
  (SELECT count(*) FROM capture.verify_manifest(NULL, NULL, '-1 hour') WHERE problem = 'unsealed') >= 10);
SELECT capture.seal('receipt', r.receipt_id) FROM capture.receipts r ORDER BY r.received_at, r.receipt_id;
SELECT capture.seal('event', e.event_id) FROM capture.events e ORDER BY e.capture_seq;
SELECT testkit.ok('E18 sealed chain verifies clean', NOT EXISTS (SELECT 1 FROM capture.verify_manifest()));
SELECT testkit.expect_error($q$INSERT INTO capture.manifest (item_kind, item_id, entry_payload, prev_hash, entry_hash)
  SELECT 'receipt', gen_random_uuid(), '\x01'::bytea, sha256('\x99'::bytea), sha256(sha256('\x99'::bytea) || '\x01'::bytea)$q$,
  'E19 disconnected entry (prev_hash is not the head)', '23514', 'manifest_head_link');
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_capture;
INSERT INTO capture.artifacts (artifact_id, event_id, kind, state, storage_ref, byte_length, sha256)
VALUES ('af000000-0000-0000-0000-000000000001','e1000000-0000-0000-0000-000000000001','image','complete','obj://img1',3,sha256('\x010203'::bytea));
RESET SESSION AUTHORIZATION;
SET SESSION AUTHORIZATION t_seal;
SELECT testkit.expect_error($q$INSERT INTO capture.manifest (item_kind, item_id, entry_payload, prev_hash, entry_hash)
  SELECT 'artifact', 'af000000-0000-0000-0000-000000000001', convert_to('{"forged":true}','UTF8'), h, sha256(h || convert_to('{"forged":true}','UTF8'))
    FROM (SELECT entry_hash h FROM capture.manifest ORDER BY entry_seq DESC LIMIT 1) x$q$,
  'E20 entry whose payload does not match the record', '23514', 'manifest_payload_match');
SELECT capture.seal('artifact', 'af000000-0000-0000-0000-000000000001');
RESET SESSION AUTHORIZATION;

\echo '--- E: verifier detects tampering by someone who bypasses triggers (superuser, rolled back)'
BEGIN;
ALTER TABLE capture.events DISABLE TRIGGER events_no_change;
UPDATE capture.events SET case_id = 'd0000000-0000-0000-0000-000000000002' WHERE event_id = 'e1000000-0000-0000-0000-000000000003';
SELECT testkit.ok('E22 record_changed after metadata edit', EXISTS (SELECT 1 FROM capture.verify_manifest() WHERE problem = 'record_changed'
  AND item_id = 'e1000000-0000-0000-0000-000000000003'));
ROLLBACK;
BEGIN;
ALTER TABLE capture.artifacts DISABLE TRIGGER artifacts_no_change;
DELETE FROM capture.artifacts WHERE artifact_id = 'af000000-0000-0000-0000-000000000001';
SELECT testkit.ok('E23 record_missing after deleting a sealed record', EXISTS (SELECT 1 FROM capture.verify_manifest() WHERE problem = 'record_missing'));
ROLLBACK;
BEGIN;
ALTER TABLE capture.manifest DISABLE TRIGGER manifest_no_change;
DELETE FROM capture.manifest WHERE entry_seq = 3;
SELECT testkit.ok('E24 broken_link after removing a middle entry', EXISTS (SELECT 1 FROM capture.verify_manifest() WHERE problem = 'broken_link' AND entry_seq = 4));
ROLLBACK;
BEGIN;
ALTER TABLE capture.manifest DISABLE TRIGGER manifest_no_change;
ALTER TABLE capture.manifest DISABLE TRIGGER manifest_link;
-- attacker drops the newest entry; the remaining chain is internally consistent, the external checkpoint is not
CREATE TEMP TABLE ck AS SELECT entry_seq, entry_hash FROM capture.manifest ORDER BY entry_seq DESC LIMIT 1;
DELETE FROM capture.manifest WHERE entry_seq = (SELECT entry_seq FROM ck);
SELECT testkit.ok('E25 internally consistent truncation still fails the external checkpoint',
  EXISTS (SELECT 1 FROM capture.verify_manifest((SELECT entry_seq FROM ck), (SELECT entry_hash FROM ck)) WHERE problem = 'checkpoint_mismatch')
  AND NOT EXISTS (SELECT 1 FROM capture.verify_manifest() WHERE problem IN ('broken_link','bad_entry_hash','bad_genesis')));
ROLLBACK;
BEGIN;
ALTER TABLE capture.manifest DISABLE TRIGGER manifest_no_change;
UPDATE capture.manifest SET prev_hash = sha256('\x42'::bytea), entry_hash = sha256(sha256('\x42'::bytea) || entry_payload) WHERE entry_seq = 1;
SELECT testkit.ok('E26 bad_genesis when the first entry does not start from zeros', EXISTS (SELECT 1 FROM capture.verify_manifest() WHERE problem = 'bad_genesis'));
ROLLBACK;
SELECT testkit.ok('E27 chain clean again after rollbacks, and matches the current checkpoint', NOT EXISTS (SELECT 1 FROM capture.verify_manifest(
  (SELECT max(entry_seq) FROM capture.manifest), (SELECT entry_hash FROM capture.manifest ORDER BY entry_seq DESC LIMIT 1))));

\echo '--- E: case-scoped downloads (as t_dl)'
SET SESSION AUTHORIZATION t_dl;
SELECT testkit.ok('E28 raw bytes released when every event of the receipt is in the requesting case',
  capture.receipt_for_case('a1000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001','user:L','report') = convert_to('{"update_id":1}','UTF8'));
SELECT testkit.ok('E29 mixed-case receipt NOT released to case 1',
  capture.receipt_for_case('a1000000-0000-0000-0000-000000000005','d0000000-0000-0000-0000-000000000001','user:L','report') IS NULL);
SELECT testkit.ok('E30 case 2 event not readable through case 1',
  NOT EXISTS (SELECT 1 FROM capture.event_for_case('e1000000-0000-0000-0000-000000000004','d0000000-0000-0000-0000-000000000001','user:L','view')));
SELECT testkit.ok('E31 own-case event readable with integrity_ok',
  (SELECT integrity_ok FROM capture.event_for_case('e1000000-0000-0000-0000-000000000003','d0000000-0000-0000-0000-000000000001','user:L','view')));
SELECT testkit.expect_error($q$SELECT raw_bytes FROM capture.receipts$q$, 'E32 download role has no table access', '42501', 'permission denied');
RESET SESSION AUTHORIZATION;
SELECT testkit.ok('E33 custody logged ok and denied downloads',
  (SELECT count(*) FROM capture.custody WHERE result = 'denied') = 2 AND (SELECT count(*) FROM capture.custody WHERE result = 'ok') = 2);

SET SESSION AUTHORIZATION t_relay;
SELECT testkit.expect_error($q$SELECT canonical_text FROM capture.events$q$, 'E34 relay cannot read message text', '42501', 'permission denied');
RESET SESSION AUTHORIZATION;
