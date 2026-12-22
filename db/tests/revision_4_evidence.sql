-- evidence_db revision 4 tests. Runs after the baseline tests, with testkit and the t_* logins.
\set ON_ERROR_STOP 1
\set QUIET 1

CREATE FUNCTION testkit.add_receipt(id uuid, p text) RETURNS void LANGUAGE sql AS $$
  INSERT INTO capture.receipts (receipt_id, tenant_id, connection_id, provider, environment, auth_method, media_type,
    raw_bytes, byte_length, sha256, collector_version)
  VALUES (id, '19000000-0000-0000-0000-000000000001', 'c9000000-0000-0000-0000-000000000001', p,
    CASE WHEN p = 'simulated' THEN 'simulated' ELSE 'authorized_test' END, 'session', 'application/pdf',
    'pdf bytes', 9, sha256('pdf bytes'), 'upload-1');
$$;
CREATE FUNCTION testkit.add_event(id uuid, rid uuid, p text, k text, org text, cid uuid, route uuid DEFAULT NULL,
                                  rev int DEFAULT 1, txt text DEFAULT NULL, engagement uuid DEFAULT NULL)
RETURNS void LANGUAGE sql AS $$
  INSERT INTO capture.events (event_id, tenant_id, first_receipt_id, element_path, element_sha256, provider, connection_id,
    kind, provider_event_id, revision, direction, origin, case_id, route_id, engagement_id, canonical_text, text_sha256, decoder_version)
  VALUES (id, '19000000-0000-0000-0000-000000000001', rid, '/file', sha256('pdf bytes'), p, 'c9000000-0000-0000-0000-000000000001',
    k, 'doc-' || p, rev, 'none', org, cid, route, engagement, txt, sha256(convert_to(txt, 'UTF8')), 'upload-1');
$$;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA testkit TO PUBLIC;

SET SESSION AUTHORIZATION t_capture;
SELECT testkit.add_receipt('a9000000-0000-0000-0000-000000000001', 'upload');
SELECT testkit.add_event('e9000000-0000-0000-0000-000000000001', 'a9000000-0000-0000-0000-000000000001', 'upload',
  'document_uploaded', 'investigator', 'd9000000-0000-0000-0000-000000000001');
INSERT INTO capture.artifacts (artifact_id, event_id, kind, state, content, byte_length, sha256) VALUES
  ('a9100000-0000-0000-0000-000000000001', 'e9000000-0000-0000-0000-000000000001', 'document', 'complete', 'pdf bytes', 9, sha256('pdf bytes'));
SELECT testkit.ok('V01 an upload is stored as receipt, event and document without a route', true);
SELECT testkit.add_event('e9000000-0000-0000-0000-000000000002', 'a9000000-0000-0000-0000-000000000001', 'upload',
  'document_uploaded', 'system', 'd9000000-0000-0000-0000-000000000001', rev => 2, txt => 'பணம் 😀 page text');
SELECT testkit.ok('V02 extracted text is stored as a new revision of the same document', true);
SELECT testkit.expect_error($q$SELECT testkit.add_event(gen_random_uuid(), 'a9000000-0000-0000-0000-000000000001', 'upload',
  'message_received', 'participant', NULL)$q$, 'V03 an upload cannot pose as a message', '23514', 'events_upload_kind_ck');
SELECT testkit.expect_error($q$SELECT testkit.add_receipt(gen_random_uuid(), 'fax')$q$,
  'V04 an unknown provider is still refused', '23514', 'receipts_provider_check');
SELECT testkit.add_receipt('a9000000-0000-0000-0000-000000000002', 'telegram');
SELECT testkit.expect_error($q$SELECT testkit.add_event(gen_random_uuid(), 'a9000000-0000-0000-0000-000000000002', 'telegram',
  'message_received', 'participant', 'd9000000-0000-0000-0000-000000000001')$q$,
  'V05 a message still needs a route to belong to a case', '23514', 'events_routed_ck');
SELECT testkit.expect_error($q$SELECT testkit.add_event(gen_random_uuid(), 'a9000000-0000-0000-0000-000000000001', 'upload',
  'document_uploaded', 'participant', 'd9000000-0000-0000-0000-000000000001')$q$,
  'V06 only an investigator or the system can add a document without a route', '23514', 'events_routed_ck');
SELECT testkit.expect_error($q$SELECT testkit.add_event(gen_random_uuid(), 'a9000000-0000-0000-0000-000000000001', 'upload',
  'document_uploaded', 'investigator', 'd9000000-0000-0000-0000-000000000001', engagement => gen_random_uuid())$q$,
  'V07 a document without a route cannot name an engagement', '23514', 'events_routed_ck');
SELECT testkit.add_receipt('a9000000-0000-0000-0000-000000000003', 'website');
SELECT testkit.add_event('e9000000-0000-0000-0000-000000000003', 'a9000000-0000-0000-0000-000000000003', 'website',
  'page_snapshot', 'system', 'd9000000-0000-0000-0000-000000000001');
SELECT testkit.ok('V08 an approved web page is stored without a route', true);
RESET SESSION AUTHORIZATION;

SET SESSION AUTHORIZATION t_seal;
SELECT capture.seal('receipt', 'a9000000-0000-0000-0000-000000000001');
SELECT capture.seal('event', 'e9000000-0000-0000-0000-000000000001');
SELECT capture.seal('artifact', 'a9100000-0000-0000-0000-000000000001');
SELECT testkit.ok('V09 uploads can be sealed and the chain still verifies',
  NOT EXISTS (SELECT 1 FROM capture.verify_manifest() WHERE problem <> 'unsealed'));
RESET SESSION AUTHORIZATION;

SET SESSION AUTHORIZATION t_dl;
SELECT testkit.ok('V10 the file can be downloaded for its own case', capture.receipt_for_case(
  'a9000000-0000-0000-0000-000000000001', 'd9000000-0000-0000-0000-000000000001', 'user:test', 'review') = 'pdf bytes');
SELECT testkit.ok('V11 another case gets nothing', capture.receipt_for_case(
  'a9000000-0000-0000-0000-000000000001', 'd9000000-0000-0000-0000-000000000002', 'user:test', 'review') IS NULL);
RESET SESSION AUTHORIZATION;
