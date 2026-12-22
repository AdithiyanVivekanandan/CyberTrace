-- CyberTrace AI · Database A · evidence_db · schema revision 3 (2026-12-21)
-- Answers one question: "What did our connectors receive or submit?"
-- Guarantees (demo protection level, see LIMITATIONS):
--   * originals are append-only (grants + triggers); every digest is checked by the database
--   * receipts and their events agree on tenant, provider and connection
--   * the manifest is one connected hash chain over canonical metadata, verifiable from outside
-- Not guaranteed: protection against a superuser who rewrites rows AND the chain AND every external
-- checkpoint copy. Every digest CHECK tests IS NOT NULL first, because a CHECK that evaluates to NULL passes.
-- Target: PostgreSQL 16. Apply as a superuser (creates roles).

BEGIN;

DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['ct_evidence_owner','ct_capture','ct_relay','ct_seal','ct_evidence_reader','ct_evidence_download'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('CREATE ROLE %I NOLOGIN', r);
    END IF;
  END LOOP;
END $$;

CREATE SCHEMA IF NOT EXISTS capture;
CREATE SCHEMA IF NOT EXISTS transport;

CREATE OR REPLACE FUNCTION capture.forbid_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'append-only table %.%: % is not allowed',
    TG_TABLE_SCHEMA, TG_TABLE_NAME, TG_OP USING ERRCODE = 'insufficient_privilege';
END $$;

-- ---------- receipts: one row per authenticated delivery whose evidence we keep ----------
CREATE TABLE capture.receipts (
  receipt_id        uuid PRIMARY KEY,
  tenant_id         uuid        NOT NULL,
  connection_id     uuid        NOT NULL,
  provider          text        NOT NULL CHECK (provider IN ('telegram','whatsapp','messenger','instagram','x','website','simulated')),
  environment       text        NOT NULL CHECK (environment IN ('authorized_test','simulated')),
  received_at       timestamptz NOT NULL DEFAULT now(),
  auth_method       text        NOT NULL,
  media_type        text        NOT NULL,
  evidence_form     text        NOT NULL DEFAULT 'original' CHECK (evidence_form IN ('original','filtered_projection')),
  raw_bytes         bytea       NOT NULL,   -- original: exact delivered bytes. projection: canonical JSON of in-scope elements only
  wrapper_sha256    bytea,                  -- projection only: digest of the full verified wrapper (cannot re-verify the HMAC)
  byte_length       integer     NOT NULL,
  sha256            bytea       NOT NULL,
  collector_version text        NOT NULL,
  CONSTRAINT receipts_len_ck    CHECK (byte_length = octet_length(raw_bytes)),
  CONSTRAINT receipts_digest_ck CHECK (sha256 = sha256(raw_bytes)),
  CONSTRAINT receipts_sim_ck    CHECK ((provider = 'simulated') = (environment = 'simulated')),
  CONSTRAINT receipts_form_ck   CHECK (
    (evidence_form = 'original' AND wrapper_sha256 IS NULL) OR
    (evidence_form = 'filtered_projection' AND wrapper_sha256 IS NOT NULL AND octet_length(wrapper_sha256) = 32 AND wrapper_sha256 <> sha256)),
  CONSTRAINT receipts_scope_uq  UNIQUE (receipt_id, tenant_id, provider, connection_id)
);
-- Mixed-scope batch policy: if every element of a verified wrapper is routed (to one or more cases), keep the
-- original bytes. If any element is out of scope, keep only a filtered projection plus the wrapper digest, and
-- a metadata-only rejection per out-of-scope element. A projection proves "derived from a delivery whose digest
-- was X"; it cannot reproduce the wrapper or re-verify its signature. Raw receipt bytes are released to a case
-- user only when every event in the receipt belongs to that case (capture.receipt_for_case).

CREATE TABLE capture.rejections (
  rejection_id   uuid PRIMARY KEY,
  connection_id  uuid,
  provider       text        NOT NULL,
  received_at    timestamptz NOT NULL DEFAULT now(),
  reason         text        NOT NULL CHECK (reason IN ('bad_signature','unknown_connection','unrouted_thread','route_revoked','too_large','malformed')),
  byte_length    integer     NOT NULL,
  sha256         bytea       NOT NULL CHECK (octet_length(sha256) = 32),
  receipt_id     uuid REFERENCES capture.receipts,
  element_path   text,
  detail         jsonb       NOT NULL DEFAULT '{}'
);

-- ---------- events ----------
CREATE TABLE capture.events (
  event_id             uuid PRIMARY KEY,
  capture_seq          bigint GENERATED ALWAYS AS IDENTITY UNIQUE,   -- ordering only; NOT a completeness marker
  tenant_id            uuid        NOT NULL,
  first_receipt_id     uuid        NOT NULL,
  element_path         text        NOT NULL,
  element_sha256       bytea       NOT NULL CHECK (octet_length(element_sha256) = 32),  -- digest of this element's canonical bytes
  provider             text        NOT NULL,
  connection_id        uuid        NOT NULL,
  kind                 text        NOT NULL CHECK (kind IN (
                         'message_received','message_edited','message_deleted','delivery_status',
                         'page_snapshot','web_reply_received','outbound_intent','outbound_result')),
  provider_event_id    text        NOT NULL,
  revision             integer     NOT NULL DEFAULT 1 CHECK (revision >= 1),
  provider_thread_ref  text,
  provider_message_ref text,          -- edits/deletes point at the original message via this ref
  direction            text        NOT NULL CHECK (direction IN ('inbound','outbound','none')),
  origin               text        NOT NULL CHECK (origin IN ('participant','bot','investigator','system','simulation')),
  provider_time        timestamptz,
  captured_at          timestamptz NOT NULL DEFAULT now(),
  route_id             uuid,
  case_id              uuid,
  engagement_id        uuid,
  canonical_text       text,
  text_sha256          bytea,
  decoder_version      text        NOT NULL,
  CONSTRAINT events_receipt_fk FOREIGN KEY (first_receipt_id, tenant_id, provider, connection_id)
             REFERENCES capture.receipts (receipt_id, tenant_id, provider, connection_id),
  CONSTRAINT events_key_uq UNIQUE (provider, connection_id, kind, provider_event_id, revision),
  CONSTRAINT events_text_digest_ck CHECK (canonical_text IS NULL OR (text_sha256 IS NOT NULL AND text_sha256 = sha256(convert_to(canonical_text,'UTF8')))),
  CONSTRAINT events_routed_ck CHECK ((case_id IS NULL) = (route_id IS NULL)),
  CONSTRAINT events_scope_uq UNIQUE (event_id, tenant_id, provider, connection_id)
);
CREATE INDEX events_thread_ix   ON capture.events (connection_id, provider_thread_ref, capture_seq);
CREATE INDEX events_case_seq_ix ON capture.events (case_id, capture_seq);
CREATE INDEX events_receipt_ix  ON capture.events (first_receipt_id);

-- every delivery of a logical event; duplicate vs conflicting delivery decided by the DB, not the app
CREATE TABLE capture.receipt_events (
  receipt_id     uuid NOT NULL,
  element_path   text NOT NULL,
  event_id       uuid NOT NULL,
  tenant_id      uuid NOT NULL,
  provider       text NOT NULL,
  connection_id  uuid NOT NULL,
  element_sha256 bytea NOT NULL CHECK (octet_length(element_sha256) = 32),
  same_bytes     boolean NOT NULL,   -- computed by trigger: false = conflicting content for the same logical key
  PRIMARY KEY (receipt_id, element_path),
  FOREIGN KEY (receipt_id, tenant_id, provider, connection_id) REFERENCES capture.receipts (receipt_id, tenant_id, provider, connection_id),
  FOREIGN KEY (event_id, tenant_id, provider, connection_id) REFERENCES capture.events (event_id, tenant_id, provider, connection_id)
);
CREATE INDEX receipt_events_event_ix ON capture.receipt_events (event_id);
CREATE OR REPLACE FUNCTION capture.receipt_events_same_bytes() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  SELECT e.element_sha256 = NEW.element_sha256 INTO NEW.same_bytes FROM capture.events e WHERE e.event_id = NEW.event_id;
  RETURN NEW;
END $$;
CREATE TRIGGER receipt_events_same_bytes BEFORE INSERT ON capture.receipt_events
  FOR EACH ROW EXECUTE FUNCTION capture.receipt_events_same_bytes();

CREATE TABLE capture.artifacts (
  artifact_id   uuid PRIMARY KEY,
  event_id      uuid        NOT NULL REFERENCES capture.events,
  kind          text        NOT NULL CHECK (kind IN ('image','document','audio','video','html_snapshot','screenshot','other')),
  state         text        NOT NULL CHECK (state IN ('complete','incomplete','failed')),
  content       bytea,
  storage_ref   text,
  byte_length   integer,
  sha256        bytea,
  captured_at   timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT artifacts_body_ck   CHECK (state <> 'complete' OR ((content IS NOT NULL) <> (storage_ref IS NOT NULL))),
  CONSTRAINT artifacts_digest_ck CHECK (content IS NULL OR (sha256 IS NOT NULL AND sha256 = sha256(content))),
  CONSTRAINT artifacts_ref_digest_ck CHECK (storage_ref IS NULL OR (sha256 IS NOT NULL AND octet_length(sha256) = 32))
);

-- ---------- manifest: ONE connected hash chain over canonical metadata ----------
CREATE OR REPLACE FUNCTION capture.manifest_payload(k text, id uuid) RETURNS bytea
LANGUAGE sql STABLE AS $$
  SELECT convert_to(j::text, 'UTF8') FROM (
    SELECT jsonb_build_object('item_kind','receipt','id',r.receipt_id,'tenant_id',r.tenant_id,'connection_id',r.connection_id,
             'provider',r.provider,'environment',r.environment,'received_at',r.received_at,'evidence_form',r.evidence_form,
             'byte_length',r.byte_length,'sha256',encode(r.sha256,'hex'),'wrapper_sha256',encode(r.wrapper_sha256,'hex')) AS j
      FROM capture.receipts r WHERE k = 'receipt' AND r.receipt_id = id
    UNION ALL
    SELECT jsonb_build_object('item_kind','event','id',e.event_id,'receipt_id',e.first_receipt_id,'element_path',e.element_path,
             'element_sha256',encode(e.element_sha256,'hex'),'kind',e.kind,'provider_event_id',e.provider_event_id,
             'revision',e.revision,'direction',e.direction,'origin',e.origin,'captured_at',e.captured_at,
             'provider_time',e.provider_time,'route_id',e.route_id,'case_id',e.case_id,'engagement_id',e.engagement_id,
             'text_sha256',encode(e.text_sha256,'hex'))
      FROM capture.events e WHERE k = 'event' AND e.event_id = id
    UNION ALL
    SELECT jsonb_build_object('item_kind','artifact','id',a.artifact_id,'event_id',a.event_id,'kind',a.kind,'state',a.state,
             'storage_ref',a.storage_ref,'byte_length',a.byte_length,'sha256',encode(a.sha256,'hex'),'captured_at',a.captured_at)
      FROM capture.artifacts a WHERE k = 'artifact' AND a.artifact_id = id
  ) x;
$$;

CREATE TABLE capture.manifest (
  entry_seq     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  item_kind     text   NOT NULL CHECK (item_kind IN ('receipt','event','artifact')),
  item_id       uuid   NOT NULL,
  entry_payload bytea  NOT NULL,
  prev_hash     bytea  NOT NULL CHECK (octet_length(prev_hash) = 32),
  entry_hash    bytea  NOT NULL,
  sealed_at     timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT manifest_chain_ck CHECK (entry_hash = sha256(prev_hash || entry_payload)),
  CONSTRAINT manifest_item_uq  UNIQUE (item_kind, item_id),
  CONSTRAINT manifest_prev_uq  UNIQUE (prev_hash)
);
-- On insert the DB itself recomputes the payload from the live row and links to the current head,
-- so a disconnected entry, a wrong predecessor or a payload that does not match the record is refused.
CREATE OR REPLACE FUNCTION capture.manifest_link() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE head bytea; p bytea;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('capture.manifest'));
  SELECT entry_hash INTO head FROM capture.manifest ORDER BY entry_seq DESC LIMIT 1;
  head := coalesce(head, decode(repeat('00',32),'hex'));
  IF NEW.prev_hash IS DISTINCT FROM head THEN
    RAISE EXCEPTION 'manifest entry does not link to the current head' USING ERRCODE = 'check_violation', CONSTRAINT = 'manifest_head_link';
  END IF;
  p := capture.manifest_payload(NEW.item_kind, NEW.item_id);
  IF p IS NULL OR NEW.entry_payload IS DISTINCT FROM p THEN
    RAISE EXCEPTION 'manifest payload does not match the sealed record' USING ERRCODE = 'check_violation', CONSTRAINT = 'manifest_payload_match';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER manifest_link BEFORE INSERT ON capture.manifest FOR EACH ROW EXECUTE FUNCTION capture.manifest_link();

-- helper used by the seal worker: seal one item in one call
CREATE OR REPLACE FUNCTION capture.seal(k text, id uuid) RETURNS bytea LANGUAGE plpgsql AS $$
DECLARE head bytea; p bytea; h bytea;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('capture.manifest'));
  SELECT entry_hash INTO head FROM capture.manifest ORDER BY entry_seq DESC LIMIT 1;
  head := coalesce(head, decode(repeat('00',32),'hex'));
  p := capture.manifest_payload(k, id);
  h := sha256(head || p);
  INSERT INTO capture.manifest (item_kind, item_id, entry_payload, prev_hash, entry_hash) VALUES (k, id, p, head, h);
  RETURN h;
END $$;

-- Verifier. Run with the head (seq, hash) last exported to the external checkpoint file.
-- Problems: bad_genesis, broken_link, bad_entry_hash, record_changed, record_missing, checkpoint_mismatch, unsealed
CREATE OR REPLACE FUNCTION capture.verify_manifest(checkpoint_seq bigint DEFAULT NULL, checkpoint_hash bytea DEFAULT NULL,
                                                   unsealed_after interval DEFAULT '5 minutes')
RETURNS TABLE (problem text, entry_seq bigint, item_kind text, item_id uuid)
LANGUAGE sql STABLE AS $$
  WITH m AS (
    SELECT m.*, lag(m.entry_hash) OVER (ORDER BY m.entry_seq) AS prev_entry_hash,
           row_number() OVER (ORDER BY m.entry_seq) AS rn
      FROM capture.manifest m)
  SELECT 'bad_genesis', m.entry_seq, m.item_kind, m.item_id FROM m WHERE m.rn = 1 AND m.prev_hash <> decode(repeat('00',32),'hex')
  UNION ALL
  SELECT 'broken_link', m.entry_seq, m.item_kind, m.item_id FROM m WHERE m.rn > 1 AND m.prev_hash IS DISTINCT FROM m.prev_entry_hash
  UNION ALL
  SELECT 'bad_entry_hash', m.entry_seq, m.item_kind, m.item_id FROM m WHERE m.entry_hash <> sha256(m.prev_hash || m.entry_payload)
  UNION ALL
  SELECT CASE WHEN capture.manifest_payload(m.item_kind, m.item_id) IS NULL THEN 'record_missing' ELSE 'record_changed' END,
         m.entry_seq, m.item_kind, m.item_id
    FROM m WHERE capture.manifest_payload(m.item_kind, m.item_id) IS DISTINCT FROM m.entry_payload
  UNION ALL
  SELECT 'checkpoint_mismatch', checkpoint_seq, NULL, NULL
   WHERE checkpoint_seq IS NOT NULL
     AND NOT EXISTS (SELECT 1 FROM capture.manifest x WHERE x.entry_seq = checkpoint_seq AND x.entry_hash = checkpoint_hash)
  UNION ALL
  SELECT 'unsealed', NULL, 'receipt', r.receipt_id FROM capture.receipts r
   WHERE r.received_at < now() - unsealed_after
     AND NOT EXISTS (SELECT 1 FROM capture.manifest x WHERE x.item_kind = 'receipt' AND x.item_id = r.receipt_id)
  UNION ALL
  SELECT 'unsealed', NULL, 'event', e.event_id FROM capture.events e
   WHERE e.captured_at < now() - unsealed_after
     AND NOT EXISTS (SELECT 1 FROM capture.manifest x WHERE x.item_kind = 'event' AND x.item_id = e.event_id);
$$;

-- Raw receipt bytes for a case user: only if every event in the receipt is routed to that case.
-- Otherwise the caller must use per-event canonical text (event_for_case). Custody is logged here.
CREATE OR REPLACE FUNCTION capture.receipt_for_case(rid uuid, cid uuid, actor text, purpose text)
RETURNS bytea LANGUAGE plpgsql SECURITY DEFINER SET search_path = capture, pg_temp AS $$
DECLARE ok boolean; b bytea;
BEGIN
  SELECT bool_and(e.case_id IS NOT DISTINCT FROM cid) AND count(*) > 0 INTO ok
    FROM capture.events e WHERE e.first_receipt_id = rid
       OR e.event_id IN (SELECT re.event_id FROM capture.receipt_events re WHERE re.receipt_id = rid);
  IF NOT coalesce(ok, false) THEN
    INSERT INTO capture.custody (actor_kind, actor_id, action, target_kind, target_id, case_id, purpose, result)
    VALUES ('user', actor, 'download', 'receipt', rid, cid, purpose, 'denied');
    RETURN NULL;
  END IF;
  SELECT raw_bytes INTO b FROM capture.receipts WHERE receipt_id = rid AND sha256 = sha256(raw_bytes);
  INSERT INTO capture.custody (actor_kind, actor_id, action, target_kind, target_id, case_id, purpose, result)
  VALUES ('user', actor, 'download', 'receipt', rid, cid, purpose, CASE WHEN b IS NULL THEN 'mismatch' ELSE 'ok' END);
  RETURN b;
END $$;

CREATE OR REPLACE FUNCTION capture.event_for_case(eid uuid, cid uuid, actor text, purpose text)
RETURNS TABLE (event_id uuid, kind text, direction text, origin text, captured_at timestamptz, provider_time timestamptz,
               provider_message_ref text, canonical_text text, text_sha256 bytea, integrity_ok boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = capture, pg_temp AS $$
BEGIN
  INSERT INTO capture.custody (actor_kind, actor_id, action, target_kind, target_id, case_id, purpose, result)
  SELECT 'user', actor, 'read', 'event', eid, cid, purpose,
         CASE WHEN EXISTS (SELECT 1 FROM capture.events e WHERE e.event_id = eid AND e.case_id = cid) THEN 'ok' ELSE 'denied' END;
  RETURN QUERY SELECT e.event_id, e.kind, e.direction, e.origin, e.captured_at, e.provider_time, e.provider_message_ref,
                      e.canonical_text, e.text_sha256,
                      (e.canonical_text IS NULL OR e.text_sha256 = sha256(convert_to(e.canonical_text,'UTF8')))
                 FROM capture.events e WHERE e.event_id = eid AND e.case_id = cid;
END $$;

CREATE TABLE capture.custody (
  entry_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  at           timestamptz NOT NULL DEFAULT now(),
  actor_kind   text NOT NULL CHECK (actor_kind IN ('user','service')),
  actor_id     text NOT NULL,
  action       text NOT NULL CHECK (action IN ('read','download','export','verify_ok','verify_fail','transfer')),
  target_kind  text NOT NULL,
  target_id    uuid NOT NULL,
  case_id      uuid,
  purpose      text,
  result       text NOT NULL CHECK (result IN ('ok','denied','mismatch','error'))
);

CREATE TABLE transport.outbox (
  event_id      uuid PRIMARY KEY REFERENCES capture.events,
  work_kind     text        NOT NULL CHECK (work_kind IN ('relay_to_case_db')),
  state         text        NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','delivered','failed')),
  attempts      integer     NOT NULL DEFAULT 0,
  next_run_at   timestamptz NOT NULL DEFAULT now(),
  lease_token   uuid,
  lease_until   timestamptz,
  last_error    text,
  delivered_at  timestamptz
);
CREATE INDEX outbox_pending_ix ON transport.outbox (next_run_at) WHERE state = 'pending';

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['receipts','rejections','events','receipt_events','artifacts','manifest','custody'] LOOP
    EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON capture.%I FOR EACH ROW EXECUTE FUNCTION capture.forbid_change()', t || '_no_change', t);
    EXECUTE format('CREATE TRIGGER %I BEFORE TRUNCATE ON capture.%I FOR EACH STATEMENT EXECUTE FUNCTION capture.forbid_change()', t || '_no_truncate', t);
  END LOOP;
END $$;

-- ---------- privileges ----------
REVOKE ALL ON SCHEMA capture, transport FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA capture FROM PUBLIC;
GRANT USAGE ON SCHEMA capture, transport TO ct_capture, ct_relay, ct_seal, ct_evidence_reader, ct_evidence_download;

GRANT INSERT ON capture.receipts, capture.rejections, capture.events, capture.receipt_events, capture.artifacts TO ct_capture;
GRANT SELECT (event_id, tenant_id, provider, connection_id, kind, provider_event_id, revision, text_sha256, element_sha256,
              provider_thread_ref, direction, origin, captured_at, case_id) ON capture.events TO ct_capture;
GRANT SELECT (receipt_id, tenant_id, provider, connection_id, sha256) ON capture.receipts TO ct_capture;
GRANT SELECT (receipt_id, element_path, event_id, same_bytes) ON capture.receipt_events TO ct_capture;   -- duplicate vs conflict result
GRANT INSERT ON transport.outbox TO ct_capture;
GRANT EXECUTE ON FUNCTION capture.receipt_events_same_bytes() TO ct_capture;

GRANT SELECT (event_id, capture_seq, tenant_id, case_id, engagement_id, route_id, kind, direction, origin,
              connection_id, provider_thread_ref, provider_message_ref, revision, text_sha256, captured_at, provider_time)
  ON capture.events TO ct_relay;
GRANT SELECT, UPDATE ON transport.outbox TO ct_relay;
GRANT INSERT ON capture.custody TO ct_relay;

GRANT SELECT ON capture.receipts, capture.events, capture.artifacts, capture.manifest TO ct_seal;
GRANT INSERT ON capture.manifest, capture.custody TO ct_seal;
GRANT EXECUTE ON FUNCTION capture.seal(text, uuid), capture.manifest_payload(text, uuid),
                          capture.verify_manifest(bigint, bytea, interval), capture.manifest_link() TO ct_seal;

GRANT SELECT ON ALL TABLES IN SCHEMA capture TO ct_evidence_reader;   -- worker-side reader (text for agents)
GRANT INSERT ON capture.custody TO ct_evidence_reader;
GRANT EXECUTE ON FUNCTION capture.manifest_payload(text, uuid), capture.verify_manifest(bigint, bytea, interval) TO ct_evidence_reader;

-- definer functions run as the non-login owner role, never as a superuser
GRANT SELECT ON capture.receipts, capture.events, capture.receipt_events TO ct_evidence_owner;
GRANT INSERT ON capture.custody TO ct_evidence_owner;
GRANT USAGE ON SCHEMA capture TO ct_evidence_owner;
ALTER FUNCTION capture.receipt_for_case(uuid, uuid, text, text) OWNER TO ct_evidence_owner;
ALTER FUNCTION capture.event_for_case(uuid, uuid, text, text) OWNER TO ct_evidence_owner;

-- API-side downloads: no table access at all, only the two case-checked functions
GRANT EXECUTE ON FUNCTION capture.receipt_for_case(uuid, uuid, text, text), capture.event_for_case(uuid, uuid, text, text) TO ct_evidence_download;

COMMIT;
