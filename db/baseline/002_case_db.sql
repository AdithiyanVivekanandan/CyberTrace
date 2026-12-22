-- CyberTrace AI · Database B · case_db · schema revision 3 (2026-12-21)
-- Permissions, processing state, interpretations, human decisions and reports. Primary data: back it up.
-- Cross-database references are (event_id, text_sha256) pairs verified through the evidence reader.
--
-- Access model
--   * Every case-scoped table has FORCE ROW LEVEL SECURITY. Reads need app.case_id (transaction-local) to match
--     and the caller to be an enabled, unrevoked member (or a trusted service). Writes additionally need role
--     lead/member. Viewers are read-only. There are no DELETE policies.
--   * Operations that must work before a case context exists (route lookup, job claim, case creation,
--     membership changes, engagement commands, reaper) are narrow SECURITY DEFINER functions owned by the
--     NOLOGIN role ct_definer, which has BYPASSRLS. No login role has BYPASSRLS.
--   * app.user_id is set by the API after authenticating the session; the database trusts the API for identity.
-- Custom SQLSTATEs: CT403 forbidden, CT409 conflict/stale, CT410 idempotency mismatch, CT422 invalid transition.
-- Target: PostgreSQL 16. Apply as a superuser (creates a BYPASSRLS role).

BEGIN;

CREATE EXTENSION IF NOT EXISTS pg_trgm;

DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['ct_case_owner','ct_api','ct_service','ct_capture_lookup','ct_relay','ct_worker','ct_dispatcher'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN EXECUTE format('CREATE ROLE %I NOLOGIN', r); END IF;
  END LOOP;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ct_definer') THEN CREATE ROLE ct_definer NOLOGIN BYPASSRLS; END IF;
END $$;
GRANT ct_service TO ct_relay, ct_worker, ct_dispatcher;

CREATE SCHEMA IF NOT EXISTS control;
CREATE SCHEMA IF NOT EXISTS channel;
CREATE SCHEMA IF NOT EXISTS work;
CREATE SCHEMA IF NOT EXISTS chat;
CREATE SCHEMA IF NOT EXISTS intel;
CREATE SCHEMA IF NOT EXISTS reports;
CREATE SCHEMA IF NOT EXISTS audit;
CREATE SCHEMA IF NOT EXISTS workflow;

CREATE OR REPLACE FUNCTION audit.forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'append-only table %.%: % is not allowed', TG_TABLE_SCHEMA, TG_TABLE_NAME, TG_OP
    USING ERRCODE = 'insufficient_privilege';
END $$;

-- =====================================================================
-- control
-- =====================================================================
CREATE TABLE control.tenants (
  tenant_id            uuid PRIMARY KEY,
  name                 text NOT NULL UNIQUE,
  external_ai_allowed  boolean NOT NULL DEFAULT false   -- live case text may go to an approved external model only if true
);

CREATE TABLE control.users (
  user_id       uuid PRIMARY KEY,
  tenant_id     uuid NOT NULL REFERENCES control.tenants,
  email         text NOT NULL UNIQUE,
  display_name  text NOT NULL,
  password_hash text NOT NULL,
  role          text NOT NULL CHECK (role IN ('investigator','supervisor','admin')),
  disabled_at   timestamptz,
  UNIQUE (tenant_id, user_id)
);

CREATE TABLE control.cases (
  case_id      uuid PRIMARY KEY,
  tenant_id    uuid NOT NULL REFERENCES control.tenants,
  case_ref     text NOT NULL,
  title        text NOT NULL,
  category     text NOT NULL DEFAULT 'undetermined' CHECK (category IN (
                 'investment_trading','recruitment','task_based','ecommerce',
                 'customer_care_impersonation','loan_financial','other_financial','undetermined')),
  background   text,
  workspace    text NOT NULL DEFAULT 'live' CHECK (workspace IN ('live','simulation')),
  status       text NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed')),
  created_by   uuid NOT NULL,
  created_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, case_ref),
  UNIQUE (tenant_id, case_id),
  FOREIGN KEY (tenant_id, created_by) REFERENCES control.users (tenant_id, user_id)
);

CREATE TABLE control.case_members (
  case_id     uuid NOT NULL REFERENCES control.cases,
  user_id     uuid NOT NULL REFERENCES control.users,
  role        text NOT NULL CHECK (role IN ('lead','member','viewer')),
  granted_by  uuid NOT NULL REFERENCES control.users,
  granted_at  timestamptz NOT NULL DEFAULT now(),
  revoked_at  timestamptz,
  PRIMARY KEY (case_id, user_id)
);

-- ---------- identity and RLS predicates (definer: they read members/users without RLS recursion) ----------
CREATE OR REPLACE FUNCTION control.current_user_id() RETURNS uuid LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$;
CREATE OR REPLACE FUNCTION control.current_case_id() RETURNS uuid LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.case_id', true), '')::uuid $$;
CREATE OR REPLACE FUNCTION control.is_service() RETURNS boolean LANGUAGE sql STABLE AS
$$ SELECT pg_has_role(session_user, 'ct_service', 'MEMBER') $$;

CREATE OR REPLACE FUNCTION control.member_role(c uuid) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = control, pg_temp AS $$
  SELECT m.role FROM control.case_members m JOIN control.users u ON u.user_id = m.user_id
   WHERE m.case_id = c AND m.user_id = control.current_user_id() AND m.revoked_at IS NULL AND u.disabled_at IS NULL;
$$;
CREATE OR REPLACE FUNCTION control.user_role() RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = control, pg_temp AS $$
  SELECT role FROM control.users WHERE user_id = control.current_user_id() AND disabled_at IS NULL;
$$;
CREATE OR REPLACE FUNCTION control.current_tenant() RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = control, pg_temp AS $$
  SELECT tenant_id FROM control.users WHERE user_id = control.current_user_id() AND disabled_at IS NULL;
$$;
CREATE OR REPLACE FUNCTION control.case_visible(c uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT c = control.current_case_id() AND (control.is_service() OR control.member_role(c) IS NOT NULL);
$$;
CREATE OR REPLACE FUNCTION control.case_writable(c uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT c = control.current_case_id() AND (control.is_service() OR control.member_role(c) IN ('lead','member'));
$$;

-- login support: the API never selects password_hash directly
CREATE OR REPLACE FUNCTION control.auth_lookup(p_email text)
RETURNS TABLE (user_id uuid, tenant_id uuid, password_hash text, role text, disabled boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = control, pg_temp AS $$
  SELECT user_id, tenant_id, password_hash, role, disabled_at IS NOT NULL FROM control.users WHERE email = lower(p_email);
$$;

CREATE TABLE control.case_leads (
  lead_id          uuid PRIMARY KEY,
  case_id          uuid NOT NULL REFERENCES control.cases,
  kind             text NOT NULL CHECK (kind IN ('phone','username','handle','profile_url','url','email','upi_id',
                                                 'account_ref','prior_complaint','prior_intelligence','other')),
  platform         text,
  value            text NOT NULL,
  normalized_value text,
  origin           text NOT NULL CHECK (origin IN ('complaint','historical')),
  source_ref       text,                           -- provenance of imported historical records (complaint no., report id)
  notes            text,
  created_by       uuid NOT NULL REFERENCES control.users,
  created_at       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (case_id, lead_id),
  CHECK (origin <> 'historical' OR source_ref IS NOT NULL)
);

CREATE TABLE control.test_participants (
  participant_id uuid PRIMARY KEY,
  case_id        uuid NOT NULL REFERENCES control.cases,
  label          text NOT NULL,
  consent_ref    text NOT NULL,
  consent_at     timestamptz NOT NULL,
  revoked_at     timestamptz,
  UNIQUE (case_id, participant_id)
);

-- =====================================================================
-- channel (tenant-scoped configuration)
-- =====================================================================
CREATE TABLE channel.connections (
  connection_id    uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL REFERENCES control.tenants,
  provider         text NOT NULL CHECK (provider IN ('telegram','whatsapp','messenger','instagram','x','website','simulated')),
  label            text NOT NULL,
  account_ref      text NOT NULL,
  secret_ref       text,                           -- name in the secret store; never the secret
  environment      text NOT NULL CHECK (environment IN ('authorized_test','simulated')),
  receive_mode     text NOT NULL CHECK (receive_mode IN ('webhook','polling','browser','fixture')),
  auth_state       text NOT NULL DEFAULT 'MISSING_CREDENTIALS' CHECK (auth_state IN (
                     'MISSING_CREDENTIALS','PENDING_APPROVAL','RESTRICTED','CONNECTED','ERROR','DISCONNECTED','SIMULATED')),
  verified_live_at timestamptz,
  token_expires_at timestamptz,
  last_checked_at  timestamptz,
  last_inbound_at  timestamptz,
  last_outbound_at timestamptz,
  last_error       text,
  UNIQUE (provider, account_ref),
  UNIQUE (tenant_id, connection_id),
  CHECK ((provider = 'simulated') = (environment = 'simulated')),
  CHECK (environment = 'authorized_test' OR verified_live_at IS NULL)
);

CREATE TABLE channel.capabilities (
  connection_id uuid NOT NULL REFERENCES channel.connections,
  operation     text NOT NULL CHECK (operation IN ('receive','send','history','attachments','delivery_status','read_status','edit_events')),
  state         text NOT NULL CHECK (state IN ('SUPPORTED','RESTRICTED','UNSUPPORTED','UNVERIFIED')),
  verified_at   timestamptz,
  detail        text,
  PRIMARY KEY (connection_id, operation)
);

CREATE TABLE channel.verification_runs (
  run_id            uuid PRIMARY KEY,
  connection_id     uuid NOT NULL REFERENCES channel.connections,
  kind              text NOT NULL CHECK (kind IN ('identity','receive','send','round_trip')),
  result            text NOT NULL CHECK (result IN ('pass','fail')),
  inbound_event_id  uuid,
  outbound_event_id uuid,
  detail            text,
  run_at            timestamptz NOT NULL DEFAULT now(),
  CHECK (kind <> 'round_trip' OR result <> 'pass' OR (inbound_event_id IS NOT NULL AND outbound_event_id IS NOT NULL))
);

CREATE TABLE channel.poll_cursors (
  connection_id uuid PRIMARY KEY REFERENCES channel.connections,
  cursor        text NOT NULL,
  updated_at    timestamptz NOT NULL DEFAULT now()
);

-- =====================================================================
-- engagements and routing
-- =====================================================================
CREATE TABLE control.engagements (
  engagement_id      uuid PRIMARY KEY,
  tenant_id          uuid NOT NULL,
  case_id            uuid NOT NULL,
  participant_id     uuid NOT NULL,
  connection_id      uuid NOT NULL,
  objective          text NOT NULL,
  test_persona       text,
  collect_allowed    boolean NOT NULL DEFAULT true,
  reply_allowed      boolean NOT NULL DEFAULT false,
  allowed_actions    text[] NOT NULL DEFAULT '{}',
  max_sends_per_hour integer NOT NULL DEFAULT 20 CHECK (max_sends_per_hour BETWEEN 0 AND 120),
  mode               text NOT NULL DEFAULT 'PENDING' CHECK (mode IN ('PENDING','ACTIVE','PAUSING','PAUSED','MANUAL','TERMINATED','EXPIRED')),
  epoch              integer NOT NULL DEFAULT 1 CHECK (epoch >= 1),
  expires_at         timestamptz NOT NULL,
  created_by         uuid NOT NULL REFERENCES control.users,
  approved_by        uuid REFERENCES control.users,
  approved_at        timestamptz,
  updated_at         timestamptz NOT NULL DEFAULT now(),
  UNIQUE (case_id, engagement_id),
  UNIQUE (case_id, engagement_id, connection_id),
  FOREIGN KEY (tenant_id, case_id) REFERENCES control.cases (tenant_id, case_id),
  FOREIGN KEY (tenant_id, connection_id) REFERENCES channel.connections (tenant_id, connection_id),
  FOREIGN KEY (case_id, participant_id) REFERENCES control.test_participants (case_id, participant_id),
  CHECK (mode = 'PENDING' OR approved_by IS NOT NULL),
  CHECK (allowed_actions <@ ARRAY['auto_reply','ask_questions','web_enquiry','web_chat']::text[])
);
CREATE OR REPLACE FUNCTION control.engagement_insert_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.mode <> 'PENDING' OR NEW.epoch <> 1 OR NEW.approved_by IS NOT NULL THEN
    RAISE EXCEPTION 'engagements start PENDING at epoch 1; approval is a command' USING ERRCODE = 'CT422';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER engagement_insert_guard BEFORE INSERT ON control.engagements FOR EACH ROW EXECUTE FUNCTION control.engagement_insert_guard();

CREATE TABLE control.engagement_commands (
  command_id      uuid PRIMARY KEY,
  case_id         uuid NOT NULL,
  engagement_id   uuid NOT NULL,
  command         text NOT NULL CHECK (command IN ('approve','pause','resume','takeover','terminate','expire','revoke_consent')),
  expected_epoch  integer NOT NULL,
  resulting_epoch integer NOT NULL,
  resulting_mode  text NOT NULL,
  actor_user_id   uuid REFERENCES control.users,
  idempotency_key text NOT NULL UNIQUE,
  request_sha256  bytea NOT NULL,
  reason          text,
  at              timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (case_id, engagement_id) REFERENCES control.engagements (case_id, engagement_id),
  CHECK (resulting_epoch = expected_epoch + 1)
);

CREATE TABLE control.thread_routes (
  route_id            uuid PRIMARY KEY,
  case_id             uuid NOT NULL,
  engagement_id       uuid NOT NULL,
  connection_id       uuid NOT NULL,
  provider_thread_ref text NOT NULL,
  status              text NOT NULL DEFAULT 'active' CHECK (status IN ('active','revoked')),
  valid_from          timestamptz NOT NULL DEFAULT now(),
  valid_to            timestamptz,
  created_by          uuid NOT NULL REFERENCES control.users,
  UNIQUE (case_id, route_id, engagement_id, connection_id, provider_thread_ref),
  FOREIGN KEY (case_id, engagement_id, connection_id) REFERENCES control.engagements (case_id, engagement_id, connection_id),
  CHECK (status = 'active' OR valid_to IS NOT NULL)
);
CREATE UNIQUE INDEX thread_routes_one_active_uq ON control.thread_routes (connection_id, provider_thread_ref) WHERE status = 'active';

-- =====================================================================
-- work
-- =====================================================================
CREATE TABLE work.event_routing (
  kind         text NOT NULL,
  origin       text NOT NULL,
  conversation text NOT NULL CHECK (conversation IN ('run','reevaluate_if_latest','invalidate_drafts','none')),
  extraction   text NOT NULL CHECK (extraction IN ('run','reprocess_revision','flag_findings','if_supported','none')),
  PRIMARY KEY (kind, origin),
  CHECK (conversation = 'none' OR origin IN ('participant','simulation'))
);
INSERT INTO work.event_routing VALUES
  ('message_received','participant','run','run'), ('message_received','simulation','run','run'),
  ('message_edited','participant','reevaluate_if_latest','reprocess_revision'),
  ('message_deleted','participant','invalidate_drafts','flag_findings'),
  ('web_reply_received','participant','run','run'),
  ('page_snapshot','system','none','if_supported'),
  ('outbound_intent','bot','none','none'), ('outbound_result','bot','none','none'),
  ('outbound_intent','investigator','none','none'), ('outbound_result','investigator','none','none'),
  ('delivery_status','system','none','none');

CREATE TABLE work.inbox (
  tenant_id     uuid NOT NULL,
  event_id      uuid NOT NULL,
  case_id       uuid NOT NULL,
  thread_id     uuid,
  kind          text NOT NULL,
  origin        text NOT NULL,
  capture_seq   bigint NOT NULL,
  text_sha256   bytea,
  accepted_at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, event_id),
  UNIQUE (case_id, event_id),
  FOREIGN KEY (tenant_id, case_id) REFERENCES control.cases (tenant_id, case_id)
);
CREATE INDEX inbox_case_seq_ix ON work.inbox (case_id, capture_seq);

CREATE TABLE work.jobs (
  job_id          uuid PRIMARY KEY,
  case_id         uuid NOT NULL REFERENCES control.cases,
  work_key        text NOT NULL UNIQUE,
  job_type        text NOT NULL CHECK (job_type IN ('conversation','extraction','correlation','profile','report','reconcile')),
  status          text NOT NULL DEFAULT 'QUEUED' CHECK (status IN ('QUEUED','LEASED','RUNNING','RETRY_WAIT','COMPLETE','FAILED','DEAD_LETTER')),
  payload         jsonb NOT NULL,
  lease_token     uuid,
  lease_until     timestamptz,
  attempts        integer NOT NULL DEFAULT 0,
  max_attempts    integer NOT NULL DEFAULT 5,
  next_run_at     timestamptz NOT NULL DEFAULT now(),
  last_error_code text,
  created_at      timestamptz NOT NULL DEFAULT now(),
  completed_at    timestamptz,
  UNIQUE (case_id, job_id),
  CHECK (status NOT IN ('LEASED','RUNNING') OR (lease_token IS NOT NULL AND lease_until IS NOT NULL))
);
CREATE INDEX jobs_ready_ix ON work.jobs (next_run_at) WHERE status IN ('QUEUED','RETRY_WAIT');

CREATE TABLE work.agent_runs (
  run_id           uuid PRIMARY KEY,
  case_id          uuid NOT NULL,
  job_id           uuid NOT NULL,
  attempt          integer NOT NULL,
  invocation_no    integer NOT NULL DEFAULT 1 CHECK (invocation_no >= 1),   -- several agent calls per job attempt
  agent            text NOT NULL CHECK (agent IN ('conversation','extraction','intelligence','profiling')),
  model_name       text NOT NULL,
  model_location   text NOT NULL CHECK (model_location IN ('local','external_approved')),
  prompt_version   text NOT NULL,
  schema_version   text NOT NULL,
  started_at       timestamptz NOT NULL DEFAULT now(),
  finished_at      timestamptz,
  outcome          text CHECK (outcome IN ('ok','invalid_output','timeout','error')),
  validated_output jsonb,
  error_code       text,
  UNIQUE (job_id, attempt, invocation_no),
  UNIQUE (case_id, run_id),
  FOREIGN KEY (case_id, job_id) REFERENCES work.jobs (case_id, job_id)
);
CREATE OR REPLACE FUNCTION work.external_model_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = work, control, pg_temp AS $$
BEGIN
  IF NEW.model_location = 'external_approved' AND NOT EXISTS (
       SELECT 1 FROM control.cases c JOIN control.tenants t ON t.tenant_id = c.tenant_id
        WHERE c.case_id = NEW.case_id AND (c.workspace = 'simulation' OR t.external_ai_allowed)) THEN
    RAISE EXCEPTION 'external model not permitted for live case data' USING ERRCODE = 'CT403';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER external_model_guard BEFORE INSERT OR UPDATE ON work.agent_runs FOR EACH ROW EXECUTE FUNCTION work.external_model_guard();

-- =====================================================================
-- chat
-- =====================================================================
CREATE TABLE chat.accounts (
  account_id           uuid PRIMARY KEY,
  case_id              uuid NOT NULL REFERENCES control.cases,
  provider             text NOT NULL,
  connection_id        uuid NOT NULL REFERENCES channel.connections,
  provider_account_ref text NOT NULL,
  display_label        text,
  kind                 text NOT NULL CHECK (kind IN ('participant','our_bot','website','historical')),
  UNIQUE (case_id, connection_id, provider_account_ref),
  UNIQUE (case_id, account_id)
);

CREATE TABLE chat.threads (
  thread_id           uuid PRIMARY KEY,
  case_id             uuid NOT NULL,
  engagement_id       uuid NOT NULL,
  route_id            uuid NOT NULL,
  connection_id       uuid NOT NULL,
  provider_thread_ref text NOT NULL,
  status              text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','PAUSED','COMPLETED','FAILED')),
  timeline_version    integer NOT NULL DEFAULT 0,
  automation_hold     boolean NOT NULL DEFAULT false,
  hold_reason         text,
  UNIQUE (route_id),
  UNIQUE (case_id, thread_id),
  FOREIGN KEY (case_id, route_id, engagement_id, connection_id, provider_thread_ref)
    REFERENCES control.thread_routes (case_id, route_id, engagement_id, connection_id, provider_thread_ref)
);
ALTER TABLE work.inbox ADD FOREIGN KEY (case_id, thread_id) REFERENCES chat.threads (case_id, thread_id);

CREATE TABLE chat.turns (
  turn_id            uuid PRIMARY KEY,
  case_id            uuid NOT NULL,
  thread_id          uuid NOT NULL,
  seq                integer NOT NULL,
  event_id           uuid NOT NULL UNIQUE,
  event_kind         text NOT NULL,
  event_revision     integer NOT NULL,
  text_sha256        bytea,
  direction          text NOT NULL CHECK (direction IN ('inbound','outbound')),
  origin             text NOT NULL CHECK (origin IN ('participant','bot','investigator','simulation')),
  author_account_id  uuid,
  supersedes_turn_id uuid REFERENCES chat.turns,
  captured_at        timestamptz NOT NULL,
  UNIQUE (thread_id, seq),
  FOREIGN KEY (case_id, thread_id) REFERENCES chat.threads (case_id, thread_id),
  FOREIGN KEY (case_id, event_id) REFERENCES work.inbox (case_id, event_id),
  FOREIGN KEY (case_id, author_account_id) REFERENCES chat.accounts (case_id, account_id)
);

CREATE TABLE chat.summaries (
  summary_id        uuid PRIMARY KEY,
  case_id           uuid NOT NULL,
  thread_id         uuid NOT NULL,
  covered_event_ids uuid[] NOT NULL,              -- exact evidence events the summary covers
  summary_text      text NOT NULL,
  run_id            uuid,
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (case_id, summary_id),
  FOREIGN KEY (case_id, thread_id) REFERENCES chat.threads (case_id, thread_id),
  FOREIGN KEY (case_id, run_id) REFERENCES work.agent_runs (case_id, run_id)
);

CREATE TABLE chat.proposals (
  proposal_id               uuid PRIMARY KEY,
  case_id                   uuid NOT NULL,
  thread_id                 uuid NOT NULL,
  engagement_id             uuid NOT NULL,
  run_id                    uuid,
  revision_of               uuid,
  action                    text NOT NULL CHECK (action IN ('draft','wait','escalate','propose_close')),
  reason_code               text NOT NULL,
  draft_text                text,
  draft_sha256              bytea,
  based_on_timeline_version integer NOT NULL,
  context_event_ids         uuid[] NOT NULL,     -- canonical: evidence event IDs given verbatim to the model
  summary_id                uuid,                -- events before these are covered by this summary
  epoch                     integer NOT NULL,
  status                    text NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT','NEEDS_REVIEW','ALLOWED','REJECTED','STALE','EXPIRED','BLOCKED')),
  policy_result             jsonb,
  expires_at                timestamptz NOT NULL,
  created_at                timestamptz NOT NULL DEFAULT now(),
  UNIQUE (case_id, proposal_id),
  FOREIGN KEY (case_id, thread_id) REFERENCES chat.threads (case_id, thread_id),
  FOREIGN KEY (case_id, engagement_id) REFERENCES control.engagements (case_id, engagement_id),
  FOREIGN KEY (case_id, run_id) REFERENCES work.agent_runs (case_id, run_id),
  FOREIGN KEY (case_id, summary_id) REFERENCES chat.summaries (case_id, summary_id),
  FOREIGN KEY (case_id, revision_of) REFERENCES chat.proposals (case_id, proposal_id),
  CHECK ((action = 'draft') = (draft_text IS NOT NULL)),
  CHECK (draft_text IS NULL OR (draft_sha256 IS NOT NULL AND draft_sha256 = sha256(convert_to(draft_text, 'UTF8'))))
);

-- Staleness gate. a_inbound = every inbound message-type event ID that evidence_db holds for this thread,
-- read by the dispatcher under the engagement lock. Returns 'OK' or a reason code.
CREATE OR REPLACE FUNCTION chat.proposal_gate(p_id uuid, a_inbound uuid[]) RETURNS text
LANGUAGE plpgsql STABLE AS $$
DECLARE p chat.proposals; e control.engagements; t chat.threads; covered uuid[]; missing int; unseen int;
BEGIN
  SELECT * INTO p FROM chat.proposals WHERE proposal_id = p_id;
  IF NOT FOUND THEN RETURN 'NOT_FOUND'; END IF;
  SELECT * INTO e FROM control.engagements WHERE engagement_id = p.engagement_id;
  SELECT * INTO t FROM chat.threads WHERE thread_id = p.thread_id;
  IF p.status <> 'ALLOWED' THEN RETURN 'NOT_ALLOWED'; END IF;
  IF p.expires_at <= now() THEN RETURN 'EXPIRED'; END IF;
  IF e.epoch <> p.epoch THEN RETURN 'EPOCH_CHANGED'; END IF;
  IF e.mode <> 'ACTIVE' OR NOT e.reply_allowed OR e.expires_at <= now() THEN RETURN 'ENGAGEMENT_NOT_ACTIVE'; END IF;
  IF t.automation_hold THEN RETURN 'THREAD_HELD'; END IF;
  SELECT count(*) INTO missing FROM unnest(a_inbound) x(id)
   WHERE NOT EXISTS (SELECT 1 FROM work.inbox i WHERE i.case_id = p.case_id AND i.event_id = x.id);
  IF missing > 0 THEN RETURN 'EVIDENCE_NOT_IN_CASE_DB'; END IF;
  SELECT coalesce(s.covered_event_ids, '{}') INTO covered FROM chat.summaries s WHERE s.summary_id = p.summary_id;
  SELECT count(*) INTO unseen FROM unnest(a_inbound) x(id)
   WHERE NOT (x.id = ANY (p.context_event_ids) OR x.id = ANY (coalesce(covered, '{}')));
  IF unseen > 0 THEN RETURN 'UNSEEN_EVENT'; END IF;
  RETURN 'OK';
END $$;

CREATE TABLE chat.proposal_reviews (
  review_id        uuid PRIMARY KEY,
  case_id          uuid NOT NULL,
  proposal_id      uuid NOT NULL,
  reviewer_id      uuid NOT NULL REFERENCES control.users,
  decision         text NOT NULL CHECK (decision IN ('approve','reject')),
  draft_sha256     bytea NOT NULL,
  epoch            integer NOT NULL,
  timeline_version integer NOT NULL,
  idempotency_key  text NOT NULL UNIQUE,
  request_sha256   bytea NOT NULL,
  rationale        text,
  at               timestamptz NOT NULL DEFAULT now(),
  UNIQUE (proposal_id),
  FOREIGN KEY (case_id, proposal_id) REFERENCES chat.proposals (case_id, proposal_id)
);

CREATE TABLE chat.dispatches (
  dispatch_id          uuid PRIMARY KEY,
  action_id            uuid NOT NULL UNIQUE,
  case_id              uuid NOT NULL,
  thread_id            uuid NOT NULL,
  engagement_id        uuid NOT NULL,
  proposal_id          uuid,
  kind                 text NOT NULL CHECK (kind IN ('chat_message','web_form','web_chat')),
  origin               text NOT NULL CHECK (origin IN ('ai','investigator')),
  actor_user_id        uuid REFERENCES control.users,
  content_text         text NOT NULL,
  content_sha256       bytea NOT NULL,
  epoch                integer NOT NULL,
  status               text NOT NULL DEFAULT 'QUEUED' CHECK (status IN ('QUEUED','PREPARED','SUBMITTING','ACCEPTED','DELIVERED','READ','FAILED','UNKNOWN','CANCELED')),
  intent_event_id      uuid,
  lease_token          uuid,
  lease_until          timestamptz,
  provider_message_ref text,
  reconciled_by        uuid REFERENCES control.users,
  reconcile_note       text,
  created_at           timestamptz NOT NULL DEFAULT now(),
  updated_at           timestamptz NOT NULL DEFAULT now(),
  UNIQUE (case_id, dispatch_id),
  FOREIGN KEY (case_id, thread_id) REFERENCES chat.threads (case_id, thread_id),
  FOREIGN KEY (case_id, engagement_id) REFERENCES control.engagements (case_id, engagement_id),
  FOREIGN KEY (case_id, proposal_id) REFERENCES chat.proposals (case_id, proposal_id),
  CHECK (content_sha256 = sha256(convert_to(content_text, 'UTF8'))),
  CHECK ((origin = 'investigator') = (actor_user_id IS NOT NULL)),
  CHECK (origin <> 'ai' OR proposal_id IS NOT NULL),
  CHECK (status NOT IN ('SUBMITTING','ACCEPTED','DELIVERED','READ','UNKNOWN') OR intent_event_id IS NOT NULL),
  CHECK (status <> 'SUBMITTING' OR (lease_token IS NOT NULL AND lease_until IS NOT NULL))
);
CREATE UNIQUE INDEX dispatches_one_per_proposal_uq ON chat.dispatches (proposal_id) WHERE proposal_id IS NOT NULL;
CREATE INDEX dispatches_submitting_ix ON chat.dispatches (engagement_id) WHERE status = 'SUBMITTING';

CREATE TABLE chat.dispatch_transitions (
  from_status text NOT NULL, to_status text NOT NULL, PRIMARY KEY (from_status, to_status));
INSERT INTO chat.dispatch_transitions VALUES
  ('QUEUED','PREPARED'),('QUEUED','CANCELED'),('PREPARED','SUBMITTING'),('PREPARED','CANCELED'),
  ('SUBMITTING','ACCEPTED'),('SUBMITTING','FAILED'),('SUBMITTING','UNKNOWN'),
  ('ACCEPTED','DELIVERED'),('ACCEPTED','READ'),('ACCEPTED','FAILED'),('DELIVERED','READ'),
  ('UNKNOWN','ACCEPTED'),('UNKNOWN','FAILED');

CREATE OR REPLACE FUNCTION control.engagement_lock(eid uuid) RETURNS void LANGUAGE sql AS
$$ SELECT pg_advisory_xact_lock(hashtextextended('engagement:' || eid::text, 0)) $$;

-- Reads the authorization state for the gate without RLS (the dispatcher already holds the case context).
CREATE OR REPLACE FUNCTION control.send_gate_state(eid uuid, tid uuid)
RETURNS TABLE (mode text, epoch integer, reply_allowed boolean, expired boolean, consent_revoked boolean,
               route_active boolean, thread_held boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = control, chat, pg_temp AS $$
  SELECT e.mode, e.epoch, e.reply_allowed, e.expires_at <= now(), p.revoked_at IS NOT NULL,
         r.status = 'active', t.automation_hold
    FROM control.engagements e
    JOIN control.test_participants p ON p.participant_id = e.participant_id
    JOIN chat.threads t ON t.thread_id = tid AND t.engagement_id = e.engagement_id
    JOIN control.thread_routes r ON r.route_id = t.route_id
   WHERE e.engagement_id = eid;
$$;

CREATE OR REPLACE FUNCTION chat.dispatch_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE g record;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.status <> 'QUEUED' THEN RAISE EXCEPTION 'dispatch must start QUEUED' USING ERRCODE = 'CT422'; END IF;
    RETURN NEW;
  END IF;
  IF (NEW.content_sha256, NEW.thread_id, NEW.engagement_id, NEW.epoch, NEW.action_id, NEW.kind, NEW.origin)
     IS DISTINCT FROM (OLD.content_sha256, OLD.thread_id, OLD.engagement_id, OLD.epoch, OLD.action_id, OLD.kind, OLD.origin) THEN
    RAISE EXCEPTION 'dispatch content, target and epoch are immutable' USING ERRCODE = 'CT422';
  END IF;
  IF NEW.status IS DISTINCT FROM OLD.status
     AND NOT EXISTS (SELECT 1 FROM chat.dispatch_transitions t WHERE t.from_status = OLD.status AND t.to_status = NEW.status) THEN
    RAISE EXCEPTION 'dispatch % -> % not allowed', OLD.status, NEW.status USING ERRCODE = 'CT422';
  END IF;
  -- the send gate, serialized with pause/takeover/terminate on the same engagement lock
  IF OLD.status = 'PREPARED' AND NEW.status = 'SUBMITTING' THEN
    PERFORM control.engagement_lock(NEW.engagement_id);
    SELECT * INTO g FROM control.send_gate_state(NEW.engagement_id, NEW.thread_id);
    IF g.epoch IS DISTINCT FROM NEW.epoch
       OR g.expired OR g.consent_revoked OR NOT g.route_active OR NOT g.reply_allowed
       OR (NEW.origin = 'ai' AND (g.mode <> 'ACTIVE' OR g.thread_held))
       OR (NEW.origin = 'investigator' AND g.mode NOT IN ('ACTIVE','MANUAL')) THEN
      RAISE EXCEPTION 'send gate closed (mode %, epoch % vs %)', g.mode, g.epoch, NEW.epoch USING ERRCODE = 'CT409';
    END IF;
    IF NEW.lease_until <= now() THEN
      RAISE EXCEPTION 'lease already expired' USING ERRCODE = 'CT409';
    END IF;
  END IF;
  -- Fencing: the database refuses any outcome other than UNKNOWN once the lease has expired. Token ownership is
  -- enforced by the dispatcher contract: every finishing UPDATE carries "AND lease_token = :mine" and treats 0 rows as lost.
  IF OLD.status = 'SUBMITTING' AND NEW.status <> 'SUBMITTING' AND OLD.lease_until < now() AND NEW.status <> 'UNKNOWN' THEN
    RAISE EXCEPTION 'lease expired: outcome must be recorded as an attempt and reconciled' USING ERRCODE = 'CT409';
  END IF;
  IF OLD.status = 'UNKNOWN' AND NEW.status <> 'UNKNOWN'
     AND (NEW.reconciled_by IS NULL OR NEW.reconciled_by IS DISTINCT FROM control.current_user_id()) THEN
    RAISE EXCEPTION 'UNKNOWN can only be resolved by the reconciling investigator' USING ERRCODE = 'CT403';
  END IF;
  NEW.updated_at := now();
  RETURN NEW;
END $$;
CREATE TRIGGER dispatch_guard BEFORE INSERT OR UPDATE ON chat.dispatches FOR EACH ROW EXECUTE FUNCTION chat.dispatch_guard();

CREATE TABLE chat.dispatch_attempts (
  attempt_id      uuid PRIMARY KEY,
  case_id         uuid NOT NULL,
  dispatch_id     uuid NOT NULL,
  attempt_no      integer NOT NULL CHECK (attempt_no >= 1),
  lease_token     uuid NOT NULL,
  started_at      timestamptz NOT NULL DEFAULT now(),
  finished_at     timestamptz,
  outcome         text CHECK (outcome IN ('accepted','failed','unknown')),
  http_status     integer,
  provider_message_ref text,
  result_event_id uuid,
  error_code      text,
  UNIQUE (dispatch_id, attempt_no),
  FOREIGN KEY (case_id, dispatch_id) REFERENCES chat.dispatches (case_id, dispatch_id)
);

CREATE TABLE chat.delivery_events (
  case_id       uuid NOT NULL,
  dispatch_id   uuid NOT NULL,
  status        text NOT NULL CHECK (status IN ('DELIVERED','READ','FAILED')),
  event_id      uuid NOT NULL,
  provider_time timestamptz,
  PRIMARY KEY (dispatch_id, status, event_id),
  FOREIGN KEY (case_id, dispatch_id) REFERENCES chat.dispatches (case_id, dispatch_id)
);

-- =====================================================================
-- intel
-- =====================================================================
CREATE TABLE intel.extractions (
  extraction_id     uuid PRIMARY KEY,
  case_id           uuid NOT NULL,
  event_id          uuid NOT NULL,
  event_revision    integer NOT NULL,
  text_sha256       bytea NOT NULL,
  processor_version text NOT NULL,
  run_id            uuid,
  state             text NOT NULL CHECK (state IN ('COMPLETE','FAILED')),
  observation_count integer NOT NULL DEFAULT 0,
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (event_id, event_revision, processor_version),
  UNIQUE (case_id, extraction_id),
  FOREIGN KEY (case_id, event_id) REFERENCES work.inbox (case_id, event_id),
  FOREIGN KEY (case_id, run_id) REFERENCES work.agent_runs (case_id, run_id)
);

CREATE TABLE intel.observations (
  observation_id     uuid PRIMARY KEY,
  case_id            uuid NOT NULL,
  extraction_id      uuid,
  lead_id            uuid,
  origin             text NOT NULL CHECK (origin IN ('extracted','historical','investigator')),
  obs_type           text NOT NULL CHECK (obs_type IN ('name','alias','phone','email','handle','profile_url','telegram_id',
                        'whatsapp_id','upi_id','bank_account','crypto_address','url','domain','location',
                        'organization','related_person','product','scheme','other')),
  raw_value          text NOT NULL,
  normalized_value   text,                         -- NULL = could not be normalized; kept for review, never matched exactly
  normalizer_version text,
  format_valid       boolean,                      -- NULL = no validator for this type
  claim_type         text NOT NULL CHECK (claim_type IN ('observed','claimed','inferred')),
  polarity           text NOT NULL CHECK (polarity IN ('affirmed','negated','hypothetical','example')),
  speaker_role       text NOT NULL CHECK (speaker_role IN ('participant','bot','investigator','quoted_third_party','unknown')),
  about_account_id   uuid,
  review_state       text NOT NULL DEFAULT 'PENDING' CHECK (review_state IN ('PENDING','ACCEPTED','REJECTED','DEFERRED','SUPERSEDED')),
  supersedes_id      uuid,
  created_at         timestamptz NOT NULL DEFAULT now(),
  UNIQUE (case_id, observation_id),
  FOREIGN KEY (case_id, extraction_id) REFERENCES intel.extractions (case_id, extraction_id),
  FOREIGN KEY (case_id, lead_id) REFERENCES control.case_leads (case_id, lead_id),
  FOREIGN KEY (case_id, about_account_id) REFERENCES chat.accounts (case_id, account_id),
  FOREIGN KEY (case_id, supersedes_id) REFERENCES intel.observations (case_id, observation_id),
  CHECK ((origin = 'extracted') = (extraction_id IS NOT NULL)),
  CHECK (origin <> 'historical' OR lead_id IS NOT NULL)
);
CREATE INDEX observations_match_ix ON intel.observations (case_id, obs_type, normalized_value)
  WHERE review_state NOT IN ('REJECTED','SUPERSEDED') AND polarity = 'affirmed';
CREATE INDEX observations_trgm_ix ON intel.observations USING gin (normalized_value gin_trgm_ops);

CREATE TABLE intel.observation_sources (
  case_id        uuid NOT NULL,
  observation_id uuid NOT NULL,
  event_id       uuid NOT NULL,
  text_sha256    bytea NOT NULL,
  field          text NOT NULL DEFAULT 'text',
  start_cp       integer NOT NULL CHECK (start_cp >= 0),
  end_cp         integer NOT NULL,
  excerpt        text NOT NULL,
  PRIMARY KEY (observation_id, event_id, start_cp),
  FOREIGN KEY (case_id, observation_id) REFERENCES intel.observations (case_id, observation_id),
  FOREIGN KEY (case_id, event_id) REFERENCES work.inbox (case_id, event_id),
  CHECK (end_cp > start_cp),
  CHECK (char_length(excerpt) = end_cp - start_cp)
);
-- At commit: an extracted observation must have >= 1 source, and every source must point at the exact
-- event and text revision its extraction analysed.
CREATE OR REPLACE FUNCTION intel.check_observation_sources() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE oid_ uuid := CASE WHEN TG_TABLE_NAME = 'observations' THEN NEW.observation_id ELSE NEW.observation_id END;
        o intel.observations; x intel.extractions;
BEGIN
  SELECT * INTO o FROM intel.observations WHERE observation_id = oid_;
  IF o.origin <> 'extracted' THEN RETURN NULL; END IF;
  SELECT * INTO x FROM intel.extractions WHERE extraction_id = o.extraction_id;
  IF NOT EXISTS (SELECT 1 FROM intel.observation_sources s WHERE s.observation_id = oid_) THEN
    RAISE EXCEPTION 'extracted observation % has no source', oid_ USING ERRCODE = 'CT422';
  END IF;
  IF EXISTS (SELECT 1 FROM intel.observation_sources s WHERE s.observation_id = oid_
              AND (s.event_id <> x.event_id OR s.text_sha256 <> x.text_sha256)) THEN
    RAISE EXCEPTION 'source does not match the analysed text revision' USING ERRCODE = 'CT422';
  END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER observation_has_source AFTER INSERT ON intel.observations
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION intel.check_observation_sources();
CREATE CONSTRAINT TRIGGER source_matches_revision AFTER INSERT ON intel.observation_sources
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION intel.check_observation_sources();

CREATE TABLE intel.observation_reviews (
  review_id       uuid PRIMARY KEY,
  case_id         uuid NOT NULL,
  observation_id  uuid NOT NULL,
  reviewer_id     uuid NOT NULL REFERENCES control.users,
  decision        text NOT NULL CHECK (decision IN ('accept','reject','defer','correct')),
  corrected_observation_id uuid,
  rationale       text,
  idempotency_key text NOT NULL UNIQUE,
  request_sha256  bytea NOT NULL,
  at              timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (case_id, observation_id) REFERENCES intel.observations (case_id, observation_id),
  FOREIGN KEY (case_id, corrected_observation_id) REFERENCES intel.observations (case_id, observation_id),
  CHECK ((decision = 'correct') = (corrected_observation_id IS NOT NULL))
);

CREATE TABLE intel.links (
  link_id          uuid PRIMARY KEY,
  case_id          uuid NOT NULL,
  account_a        uuid NOT NULL,
  account_b        uuid NOT NULL,
  relation_type    text NOT NULL CHECK (relation_type IN ('shared_contact_claim','shared_payment_identifier','shared_infrastructure',
                     'shared_mention','similar_identifier','similar_narrative','contradiction')),   -- no identity relation exists
  basis_type       text NOT NULL,
  basis_value      text NOT NULL,
  current_revision integer NOT NULL DEFAULT 1,
  UNIQUE (case_id, account_a, account_b, relation_type, basis_type, basis_value),
  UNIQUE (case_id, link_id),
  FOREIGN KEY (case_id, account_a) REFERENCES chat.accounts (case_id, account_id),
  FOREIGN KEY (case_id, account_b) REFERENCES chat.accounts (case_id, account_id),
  CHECK (account_a <= account_b)                  -- '=' allowed only for contradictions within one account
);

CREATE TABLE intel.link_versions (
  case_id      uuid NOT NULL,
  link_id      uuid NOT NULL,
  revision     integer NOT NULL,
  rule_version text NOT NULL,
  strength     text NOT NULL CHECK (strength IN ('exact','contextual','weak')),
  status       text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','ACCEPTED','REJECTED','DEFERRED','SUPERSEDED')),
  explanation  text,
  created_at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (link_id, revision),
  UNIQUE (case_id, link_id, revision),
  FOREIGN KEY (case_id, link_id) REFERENCES intel.links (case_id, link_id)
);

CREATE TABLE intel.link_support (
  case_id        uuid NOT NULL,
  link_id        uuid NOT NULL,
  revision       integer NOT NULL,
  observation_id uuid NOT NULL,
  role           text NOT NULL CHECK (role IN ('supports','conflicts')),
  PRIMARY KEY (link_id, revision, observation_id),
  FOREIGN KEY (case_id, link_id, revision) REFERENCES intel.link_versions (case_id, link_id, revision),
  FOREIGN KEY (case_id, observation_id) REFERENCES intel.observations (case_id, observation_id)
);

-- attribution rules for evidence that supports a link
CREATE OR REPLACE FUNCTION intel.link_support_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE o intel.observations; rt text;
BEGIN
  SELECT * INTO o FROM intel.observations WHERE observation_id = NEW.observation_id;
  SELECT relation_type INTO rt FROM intel.links WHERE link_id = NEW.link_id;
  IF NEW.role = 'supports' THEN
    IF o.review_state IN ('REJECTED','SUPERSEDED') THEN
      RAISE EXCEPTION 'rejected or superseded observation cannot support a link' USING ERRCODE = 'CT422';
    END IF;
    IF rt IN ('shared_contact_claim','shared_payment_identifier')
       AND NOT (o.polarity = 'affirmed' AND o.speaker_role = 'participant' AND o.claim_type IN ('observed','claimed')
                OR o.origin = 'historical') THEN
      RAISE EXCEPTION 'only affirmed first-party statements support a shared contact or payment claim' USING ERRCODE = 'CT422';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER link_support_guard BEFORE INSERT ON intel.link_support FOR EACH ROW EXECUTE FUNCTION intel.link_support_guard();

CREATE OR REPLACE FUNCTION intel.link_versions_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE rt text;
BEGIN
  SELECT relation_type INTO rt FROM intel.links WHERE link_id = NEW.link_id;
  IF NEW.strength = 'weak' AND rt NOT IN ('similar_identifier','similar_narrative','shared_mention') THEN
    RAISE EXCEPTION 'weak similarity can only back a similarity or mention link' USING ERRCODE = 'CT422';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF (to_jsonb(NEW) - 'status') IS DISTINCT FROM (to_jsonb(OLD) - 'status') THEN
      RAISE EXCEPTION 'link_versions: only status may change' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.status = 'ACCEPTED' AND (
         NOT EXISTS (SELECT 1 FROM intel.link_support s WHERE s.link_id = NEW.link_id AND s.revision = NEW.revision AND s.role = 'supports')
         OR EXISTS (SELECT 1 FROM intel.link_support s JOIN intel.observations o ON o.observation_id = s.observation_id
                     WHERE s.link_id = NEW.link_id AND s.revision = NEW.revision AND s.role = 'supports'
                       AND o.review_state IN ('REJECTED','SUPERSEDED'))) THEN
      RAISE EXCEPTION 'cannot accept a link whose support is missing, rejected or superseded' USING ERRCODE = 'CT422';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER link_versions_guard BEFORE INSERT OR UPDATE ON intel.link_versions FOR EACH ROW EXECUTE FUNCTION intel.link_versions_guard();

CREATE TABLE intel.link_reviews (
  review_id       uuid PRIMARY KEY,
  case_id         uuid NOT NULL,
  link_id         uuid NOT NULL,
  revision        integer NOT NULL,
  reviewer_id     uuid NOT NULL REFERENCES control.users,
  decision        text NOT NULL CHECK (decision IN ('accept','reject','defer')),
  rationale       text NOT NULL,
  idempotency_key text NOT NULL UNIQUE,
  request_sha256  bytea NOT NULL,
  at              timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (case_id, link_id, revision) REFERENCES intel.link_versions (case_id, link_id, revision)
);

CREATE TABLE intel.assessments (
  assessment_id uuid PRIMARY KEY,
  case_id       uuid NOT NULL,
  account_id    uuid,
  category      text NOT NULL CHECK (category IN ('investment_trading','recruitment','task_based','ecommerce',
                   'customer_care_impersonation','loan_financial','other_financial','undetermined')),
  rationale     text NOT NULL,
  run_id        uuid,
  review_state  text NOT NULL DEFAULT 'PENDING' CHECK (review_state IN ('PENDING','ACCEPTED','REJECTED','DEFERRED','SUPERSEDED')),
  created_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (case_id, assessment_id),
  FOREIGN KEY (case_id, account_id) REFERENCES chat.accounts (case_id, account_id),
  FOREIGN KEY (case_id, run_id) REFERENCES work.agent_runs (case_id, run_id)
);
CREATE TABLE intel.assessment_support (
  case_id        uuid NOT NULL,
  assessment_id  uuid NOT NULL,
  observation_id uuid NOT NULL,
  PRIMARY KEY (assessment_id, observation_id),
  FOREIGN KEY (case_id, assessment_id) REFERENCES intel.assessments (case_id, assessment_id),
  FOREIGN KEY (case_id, observation_id) REFERENCES intel.observations (case_id, observation_id)
);

CREATE TABLE intel.account_profile_versions (
  case_id      uuid NOT NULL,
  account_id   uuid NOT NULL,
  version      integer NOT NULL,
  snapshot_id  uuid,
  content      jsonb NOT NULL,
  run_id       uuid,
  review_state text NOT NULL DEFAULT 'PENDING' CHECK (review_state IN ('PENDING','ACCEPTED','REJECTED','SUPERSEDED')),
  stale        boolean NOT NULL DEFAULT false,
  created_at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (account_id, version),
  FOREIGN KEY (case_id, account_id) REFERENCES chat.accounts (case_id, account_id),
  FOREIGN KEY (case_id, run_id) REFERENCES work.agent_runs (case_id, run_id)
);

CREATE TABLE intel.remarks (
  remark_id    uuid PRIMARY KEY,
  case_id      uuid NOT NULL REFERENCES control.cases,
  target_kind  text NOT NULL CHECK (target_kind IN ('case','observation','link','assessment','profile','report')),
  target_id    uuid NOT NULL,
  author_id    uuid NOT NULL REFERENCES control.users,
  body         text NOT NULL,
  is_follow_up boolean NOT NULL DEFAULT false,
  at           timestamptz NOT NULL DEFAULT now()
);

-- reviewer / author must be the authenticated user of this transaction (services excepted)
CREATE OR REPLACE FUNCTION control.actor_is_session_user() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE who uuid := coalesce(to_jsonb(NEW)->>'reviewer_id', to_jsonb(NEW)->>'author_id')::uuid;
BEGIN
  IF NOT control.is_service() AND who IS DISTINCT FROM control.current_user_id() THEN
    RAISE EXCEPTION 'actor must be the authenticated user' USING ERRCODE = 'CT403';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER actor_check BEFORE INSERT ON chat.proposal_reviews FOR EACH ROW EXECUTE FUNCTION control.actor_is_session_user();
CREATE TRIGGER actor_check BEFORE INSERT ON intel.observation_reviews FOR EACH ROW EXECUTE FUNCTION control.actor_is_session_user();
CREATE TRIGGER actor_check BEFORE INSERT ON intel.link_reviews FOR EACH ROW EXECUTE FUNCTION control.actor_is_session_user();
CREATE TRIGGER actor_check BEFORE INSERT ON intel.remarks FOR EACH ROW EXECUTE FUNCTION control.actor_is_session_user();

-- =====================================================================
-- reports
-- =====================================================================
CREATE TABLE reports.snapshots (
  snapshot_id       uuid PRIMARY KEY,
  case_id           uuid NOT NULL REFERENCES control.cases,
  inputs_frozen_at  timestamptz NOT NULL,
  input_count       integer NOT NULL CHECK (input_count >= 0),
  rule_version      text NOT NULL,
  status            text NOT NULL DEFAULT 'BUILDING' CHECK (status IN ('BUILDING','READY','RELEASED','STALE')),
  coverage_complete boolean,
  created_by        uuid NOT NULL REFERENCES control.users,
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (case_id, snapshot_id),
  CHECK (status = 'BUILDING' OR coverage_complete IS NOT NULL)
);

CREATE TABLE reports.snapshot_inputs (
  case_id          uuid NOT NULL,
  snapshot_id      uuid NOT NULL,
  event_id         uuid NOT NULL,
  text_sha256      bytea,
  in_case_db       boolean NOT NULL,
  extraction_state text NOT NULL CHECK (extraction_state IN ('COMPLETE','PENDING','FAILED','NOT_APPLICABLE')),
  extraction_id    uuid,
  PRIMARY KEY (snapshot_id, event_id),
  FOREIGN KEY (case_id, snapshot_id) REFERENCES reports.snapshots (case_id, snapshot_id),
  FOREIGN KEY (case_id, extraction_id) REFERENCES intel.extractions (case_id, extraction_id),
  CHECK (extraction_state <> 'COMPLETE' OR extraction_id IS NOT NULL)
);

-- everything a released report relied on, pinned by id and revision
CREATE TABLE reports.snapshot_items (
  case_id       uuid NOT NULL,
  snapshot_id   uuid NOT NULL,
  item_kind     text NOT NULL CHECK (item_kind IN ('observation','link_version','observation_review','link_review',
                  'assessment','profile_version','agent_run','extraction')),
  item_id       uuid NOT NULL,
  item_revision integer NOT NULL DEFAULT 0,
  PRIMARY KEY (snapshot_id, item_kind, item_id, item_revision),
  FOREIGN KEY (case_id, snapshot_id) REFERENCES reports.snapshots (case_id, snapshot_id)
);

CREATE OR REPLACE FUNCTION reports.snapshot_member_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (SELECT status FROM reports.snapshots WHERE snapshot_id = NEW.snapshot_id) <> 'BUILDING' THEN
    RAISE EXCEPTION 'snapshot membership is frozen once READY' USING ERRCODE = 'CT422';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER snapshot_member_guard BEFORE INSERT ON reports.snapshot_inputs FOR EACH ROW EXECUTE FUNCTION reports.snapshot_member_guard();
CREATE TRIGGER snapshot_member_guard BEFORE INSERT ON reports.snapshot_items  FOR EACH ROW EXECUTE FUNCTION reports.snapshot_member_guard();

CREATE OR REPLACE FUNCTION reports.snapshot_status_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE n int; incomplete int;
BEGIN
  IF (to_jsonb(NEW) - 'status' - 'coverage_complete') IS DISTINCT FROM (to_jsonb(OLD) - 'status' - 'coverage_complete') THEN
    RAISE EXCEPTION 'snapshot fields are immutable' USING ERRCODE = 'CT422';
  END IF;
  IF OLD.status = NEW.status THEN
    IF NEW.coverage_complete IS DISTINCT FROM OLD.coverage_complete THEN
      RAISE EXCEPTION 'coverage is computed, not set' USING ERRCODE = 'CT422';
    END IF;
    RETURN NEW;
  END IF;
  IF NOT ((OLD.status, NEW.status) IN (('BUILDING','READY'),('READY','RELEASED'),('READY','STALE'),('RELEASED','STALE'))) THEN
    RAISE EXCEPTION 'snapshot % -> % not allowed', OLD.status, NEW.status USING ERRCODE = 'CT422';
  END IF;
  IF NEW.status = 'READY' THEN
    SELECT count(*), count(*) FILTER (WHERE NOT in_case_db OR extraction_state IN ('PENDING','FAILED'))
      INTO n, incomplete FROM reports.snapshot_inputs WHERE snapshot_id = NEW.snapshot_id;
    IF n <> NEW.input_count THEN
      RAISE EXCEPTION 'snapshot has % inputs but declares %', n, NEW.input_count USING ERRCODE = 'CT422';
    END IF;
    NEW.coverage_complete := (incomplete = 0);     -- computed by the database, never trusted from the caller
  ELSE
    NEW.coverage_complete := OLD.coverage_complete;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER snapshot_status_guard BEFORE UPDATE ON reports.snapshots FOR EACH ROW EXECUTE FUNCTION reports.snapshot_status_guard();

CREATE TABLE reports.report_versions (
  report_id      uuid PRIMARY KEY,
  case_id        uuid NOT NULL,
  snapshot_id    uuid NOT NULL,
  version        integer NOT NULL,
  kind           text NOT NULL CHECK (kind IN ('partial_preview','final')),
  rendered_ref   text,                             -- immutable object reference of the rendered report
  content_sha256 bytea,
  released_by    uuid REFERENCES control.users,
  released_at    timestamptz,
  UNIQUE (snapshot_id, version),
  UNIQUE (case_id, report_id),
  FOREIGN KEY (case_id, snapshot_id) REFERENCES reports.snapshots (case_id, snapshot_id),
  CHECK (kind = 'final' OR released_at IS NULL),
  CHECK (released_at IS NULL OR (released_by IS NOT NULL AND rendered_ref IS NOT NULL AND content_sha256 IS NOT NULL AND octet_length(content_sha256) = 32))
);
CREATE OR REPLACE FUNCTION reports.report_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s reports.snapshots;
BEGIN
  SELECT * INTO s FROM reports.snapshots WHERE snapshot_id = NEW.snapshot_id;
  IF NEW.kind = 'final' AND (s.status NOT IN ('READY','RELEASED') OR s.coverage_complete IS NOT TRUE) THEN
    RAISE EXCEPTION 'a final report needs a READY snapshot with complete coverage' USING ERRCODE = 'CT422';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF OLD.released_at IS NOT NULL THEN RAISE EXCEPTION 'released report is immutable' USING ERRCODE = 'insufficient_privilege'; END IF;
    IF (to_jsonb(NEW) - 'released_by' - 'released_at' - 'rendered_ref' - 'content_sha256')
       IS DISTINCT FROM (to_jsonb(OLD) - 'released_by' - 'released_at' - 'rendered_ref' - 'content_sha256') THEN
      RAISE EXCEPTION 'only release fields may change' USING ERRCODE = 'CT422';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER report_guard BEFORE INSERT OR UPDATE ON reports.report_versions FOR EACH ROW EXECUTE FUNCTION reports.report_guard();

-- each exported file's digest lives here, outside the file (an evidence ZIP never contains its own digest;
-- its manifest.json lists the digests of the files inside it)
CREATE TABLE reports.exports (
  export_id    uuid PRIMARY KEY,
  case_id      uuid NOT NULL,
  report_id    uuid NOT NULL,
  format       text NOT NULL CHECK (format IN ('pdf','csv','xlsx','evidence_zip')),
  file_ref     text NOT NULL,
  sha256       bytea NOT NULL CHECK (octet_length(sha256) = 32),
  byte_length  bigint NOT NULL,
  exported_by  uuid NOT NULL REFERENCES control.users,
  exported_at  timestamptz NOT NULL DEFAULT now(),
  UNIQUE (report_id, format),
  FOREIGN KEY (case_id, report_id) REFERENCES reports.report_versions (case_id, report_id)
);

-- =====================================================================
-- audit
-- =====================================================================
CREATE TABLE audit.journal (
  entry_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id   uuid NOT NULL REFERENCES control.tenants,
  case_id     uuid REFERENCES control.cases,
  actor_kind  text NOT NULL CHECK (actor_kind IN ('user','service','agent')),
  actor_id    text NOT NULL,
  action      text NOT NULL,
  target_kind text NOT NULL,
  target_id   text NOT NULL,
  detail      jsonb NOT NULL DEFAULT '{}',
  at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE audit.case_seq (case_id uuid PRIMARY KEY REFERENCES control.cases, last_seq bigint NOT NULL DEFAULT 0);

CREATE TABLE audit.ui_events (
  case_id    uuid NOT NULL REFERENCES control.cases,
  seq        bigint NOT NULL,
  event_type text NOT NULL CHECK (event_type IN ('message.captured','job.updated','observation.created','observation.reviewed',
                 'link.revised','link.reviewed','proposal.held','proposal.updated','engagement.changed',
                 'dispatch.updated','connection.changed','report.ready','alert')),
  payload    jsonb NOT NULL,
  at         timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (case_id, seq)
);

CREATE OR REPLACE FUNCTION audit.emit(c uuid, t text, p jsonb) RETURNS bigint
LANGUAGE sql SECURITY DEFINER SET search_path = audit, pg_temp AS $$
  WITH s AS (
    INSERT INTO audit.case_seq AS cs (case_id, last_seq) VALUES (c, 1)
    ON CONFLICT (case_id) DO UPDATE SET last_seq = cs.last_seq + 1 RETURNING last_seq)
  INSERT INTO audit.ui_events (case_id, seq, event_type, payload) SELECT c, s.last_seq, t, p FROM s RETURNING seq;
$$;

CREATE OR REPLACE FUNCTION audit.log(c uuid, act text, tk text, tid text, d jsonb DEFAULT '{}') RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = audit, control, pg_temp AS $$
  INSERT INTO audit.journal (tenant_id, case_id, actor_kind, actor_id, action, target_kind, target_id, detail)
  SELECT coalesce((SELECT tenant_id FROM control.cases WHERE case_id = c), control.current_tenant()), c,
         CASE WHEN control.is_service() THEN 'service' ELSE 'user' END,
         coalesce(control.current_user_id()::text, session_user::text), act, tk, tid, d;
$$;

-- =====================================================================
-- definer operations (the only paths that work without a case context)
-- =====================================================================

-- capture: resolve exactly one (connection, thread) to its route; nothing else is discoverable
CREATE OR REPLACE FUNCTION control.resolve_route(p_connection uuid, p_thread_ref text)
RETURNS TABLE (route_id uuid, tenant_id uuid, case_id uuid, engagement_id uuid, collect_allowed boolean, environment text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = control, channel, pg_temp AS $$
  SELECT r.route_id, e.tenant_id, r.case_id, r.engagement_id, e.collect_allowed, c.environment
    FROM control.thread_routes r
    JOIN control.engagements e ON e.engagement_id = r.engagement_id
    JOIN control.test_participants p ON p.participant_id = e.participant_id
    JOIN channel.connections c ON c.connection_id = r.connection_id
   WHERE r.connection_id = p_connection AND r.provider_thread_ref = p_thread_ref AND r.status = 'active'
     AND e.mode IN ('ACTIVE','PAUSING','PAUSED','MANUAL') AND e.collect_allowed
     AND e.expires_at > now() AND p.revoked_at IS NULL;
$$;
CREATE OR REPLACE FUNCTION control.resolve_connection(p_connection uuid)
RETURNS TABLE (tenant_id uuid, provider text, environment text, receive_mode text, auth_state text, secret_ref text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = channel, pg_temp AS $$
  SELECT tenant_id, provider, environment, receive_mode, auth_state, secret_ref FROM channel.connections WHERE connection_id = p_connection;
$$;

-- API: create a case and make the creator its lead
CREATE OR REPLACE FUNCTION control.create_case(p_case_id uuid, p_case_ref text, p_title text, p_category text, p_workspace text, p_background text)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = control, pg_temp AS $$
DECLARE u control.users;
BEGIN
  SELECT * INTO u FROM control.users WHERE user_id = control.current_user_id() AND disabled_at IS NULL;
  IF NOT FOUND OR u.role NOT IN ('investigator','supervisor') THEN
    RAISE EXCEPTION 'only an enabled investigator or supervisor can create a case' USING ERRCODE = 'CT403';
  END IF;
  INSERT INTO control.cases (case_id, tenant_id, case_ref, title, category, workspace, background, created_by)
  VALUES (p_case_id, u.tenant_id, p_case_ref, p_title, coalesce(p_category,'undetermined'), coalesce(p_workspace,'live'), p_background, u.user_id);
  INSERT INTO control.case_members (case_id, user_id, role, granted_by) VALUES (p_case_id, u.user_id, 'lead', u.user_id);
  PERFORM audit.log(p_case_id, 'case.create', 'case', p_case_id::text);
  RETURN p_case_id;
END $$;

-- API: grant or change membership (lead of the case, same tenant, enabled target)
CREATE OR REPLACE FUNCTION control.grant_membership(p_case uuid, p_user uuid, p_role text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = control, pg_temp AS $$
BEGIN
  IF control.member_role(p_case) IS DISTINCT FROM 'lead' THEN
    RAISE EXCEPTION 'only the case lead can grant membership' USING ERRCODE = 'CT403';
  END IF;
  IF p_role NOT IN ('lead','member','viewer') THEN RAISE EXCEPTION 'bad role' USING ERRCODE = 'CT422'; END IF;
  IF NOT EXISTS (SELECT 1 FROM control.users u JOIN control.cases c ON c.tenant_id = u.tenant_id
                  WHERE u.user_id = p_user AND c.case_id = p_case AND u.disabled_at IS NULL) THEN
    RAISE EXCEPTION 'user not in this tenant or disabled' USING ERRCODE = 'CT403';
  END IF;
  INSERT INTO control.case_members (case_id, user_id, role, granted_by)
  VALUES (p_case, p_user, p_role, control.current_user_id())
  ON CONFLICT (case_id, user_id) DO UPDATE SET role = EXCLUDED.role, granted_by = EXCLUDED.granted_by, granted_at = now(), revoked_at = NULL;
  PERFORM audit.log(p_case, 'membership.grant', 'user', p_user::text, jsonb_build_object('role', p_role));
END $$;

CREATE OR REPLACE FUNCTION control.revoke_membership(p_case uuid, p_user uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = control, pg_temp AS $$
BEGIN
  IF control.member_role(p_case) IS DISTINCT FROM 'lead' THEN
    RAISE EXCEPTION 'only the case lead can revoke membership' USING ERRCODE = 'CT403';
  END IF;
  UPDATE control.case_members SET revoked_at = now() WHERE case_id = p_case AND user_id = p_user AND revoked_at IS NULL;
  PERFORM audit.log(p_case, 'membership.revoke', 'user', p_user::text);
END $$;

-- PAUSING -> PAUSED once no send is in SUBMITTING. Called after commands, by the dispatcher and by the reaper.
CREATE OR REPLACE FUNCTION control.complete_pause(eid uuid) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = control, chat, pg_temp AS $$
DECLARE m text; c uuid;
BEGIN
  PERFORM control.engagement_lock(eid);
  SELECT mode, case_id INTO m, c FROM control.engagements WHERE engagement_id = eid;
  IF m = 'PAUSING' AND NOT EXISTS (SELECT 1 FROM chat.dispatches d WHERE d.engagement_id = eid AND d.status = 'SUBMITTING') THEN
    UPDATE control.engagements SET mode = 'PAUSED', updated_at = now() WHERE engagement_id = eid;
    PERFORM audit.emit(c, 'engagement.changed', jsonb_build_object('engagement_id', eid, 'mode', 'PAUSED'));
    RETURN 'PAUSED';
  END IF;
  RETURN m;
END $$;

-- API: every engagement state change goes through here
CREATE OR REPLACE FUNCTION control.engagement_command(p_eid uuid, p_cmd text, p_expected_epoch integer,
                                                      p_idem text, p_request_sha bytea, p_reason text DEFAULT NULL)
RETURNS TABLE (mode text, epoch integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = control, chat, pg_temp AS $$
DECLARE e control.engagements; prev control.engagement_commands; r text; new_mode text; part control.test_participants;
BEGIN
  SELECT * INTO prev FROM control.engagement_commands WHERE idempotency_key = p_idem;
  IF FOUND THEN
    IF prev.request_sha256 <> p_request_sha OR prev.engagement_id <> p_eid THEN
      RAISE EXCEPTION 'idempotency key reused with a different request' USING ERRCODE = 'CT410';
    END IF;
    RETURN QUERY SELECT x.mode, x.epoch FROM control.engagements x WHERE x.engagement_id = p_eid; RETURN;
  END IF;
  PERFORM control.engagement_lock(p_eid);
  SELECT * INTO e FROM control.engagements WHERE engagement_id = p_eid FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'no such engagement' USING ERRCODE = 'CT403'; END IF;
  r := control.member_role(e.case_id);
  IF r IS NULL OR r = 'viewer' THEN RAISE EXCEPTION 'not allowed to control this engagement' USING ERRCODE = 'CT403'; END IF;
  IF p_cmd IN ('approve','terminate') AND r <> 'lead' THEN
    RAISE EXCEPTION 'only the case lead can %', p_cmd USING ERRCODE = 'CT403';
  END IF;
  IF e.epoch <> p_expected_epoch THEN
    RAISE EXCEPTION 'epoch conflict: expected %, current %', p_expected_epoch, e.epoch USING ERRCODE = 'CT409';
  END IF;
  SELECT * INTO part FROM control.test_participants WHERE participant_id = e.participant_id;
  new_mode := CASE
    WHEN p_cmd = 'approve'   AND e.mode = 'PENDING' AND part.revoked_at IS NULL AND e.expires_at > now() THEN 'ACTIVE'
    WHEN p_cmd = 'pause'     AND e.mode IN ('ACTIVE','MANUAL') THEN 'PAUSING'
    WHEN p_cmd = 'takeover'  AND e.mode IN ('ACTIVE','PAUSED') THEN 'MANUAL'
    WHEN p_cmd = 'resume'    AND e.mode IN ('PAUSED','MANUAL') AND part.revoked_at IS NULL AND e.expires_at > now() THEN 'ACTIVE'
    WHEN p_cmd = 'terminate' AND e.mode NOT IN ('TERMINATED','EXPIRED') THEN 'TERMINATED'
    ELSE NULL END;
  IF new_mode IS NULL THEN
    RAISE EXCEPTION 'command % not allowed from %', p_cmd, e.mode USING ERRCODE = 'CT422';
  END IF;
  UPDATE control.engagements x
     SET mode = new_mode, epoch = x.epoch + 1, updated_at = now(),
         approved_by = CASE WHEN p_cmd = 'approve' THEN control.current_user_id() ELSE x.approved_by END,
         approved_at = CASE WHEN p_cmd = 'approve' THEN now() ELSE x.approved_at END
   WHERE x.engagement_id = p_eid;
  IF new_mode = 'TERMINATED' THEN
    UPDATE control.thread_routes SET status = 'revoked', valid_to = now() WHERE engagement_id = p_eid AND status = 'active';
  END IF;
  INSERT INTO control.engagement_commands (command_id, case_id, engagement_id, command, expected_epoch, resulting_epoch,
                                           resulting_mode, actor_user_id, idempotency_key, request_sha256, reason)
  VALUES (gen_random_uuid(), e.case_id, p_eid, p_cmd, e.epoch, e.epoch + 1, new_mode, control.current_user_id(), p_idem, p_request_sha, p_reason);
  PERFORM audit.emit(e.case_id, 'engagement.changed', jsonb_build_object('engagement_id', p_eid, 'mode', new_mode, 'epoch', e.epoch + 1));
  PERFORM audit.log(e.case_id, 'engagement.' || p_cmd, 'engagement', p_eid::text, jsonb_build_object('epoch', e.epoch + 1));
  IF new_mode = 'PAUSING' THEN new_mode := control.complete_pause(p_eid); END IF;
  RETURN QUERY SELECT new_mode, e.epoch + 1;
END $$;

-- API: consent withdrawn -> terminate every open engagement of that participant and revoke its routes
CREATE OR REPLACE FUNCTION control.revoke_consent(p_participant uuid, p_reason text)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = control, pg_temp AS $$
DECLARE pr control.test_participants; e record; n int := 0;
BEGIN
  SELECT * INTO pr FROM control.test_participants WHERE participant_id = p_participant;
  IF control.member_role(pr.case_id) NOT IN ('lead','member') OR control.member_role(pr.case_id) IS NULL THEN
    RAISE EXCEPTION 'not allowed' USING ERRCODE = 'CT403';
  END IF;
  UPDATE control.test_participants SET revoked_at = now() WHERE participant_id = p_participant AND revoked_at IS NULL;
  FOR e IN SELECT * FROM control.engagements WHERE participant_id = p_participant AND mode NOT IN ('TERMINATED','EXPIRED') LOOP
    PERFORM control.engagement_lock(e.engagement_id);
    UPDATE control.engagements SET mode = 'TERMINATED', epoch = epoch + 1, updated_at = now() WHERE engagement_id = e.engagement_id;
    UPDATE control.thread_routes SET status = 'revoked', valid_to = now() WHERE engagement_id = e.engagement_id AND status = 'active';
    INSERT INTO control.engagement_commands (command_id, case_id, engagement_id, command, expected_epoch, resulting_epoch,
                                             resulting_mode, actor_user_id, idempotency_key, request_sha256, reason)
    VALUES (gen_random_uuid(), e.case_id, e.engagement_id, 'revoke_consent', e.epoch, e.epoch + 1, 'TERMINATED',
            control.current_user_id(), 'consent:' || e.engagement_id || ':' || e.epoch, sha256(convert_to(coalesce(p_reason,''),'UTF8')), p_reason);
    n := n + 1;
  END LOOP;
  PERFORM audit.log(pr.case_id, 'participant.revoke_consent', 'participant', p_participant::text);
  RETURN n;
END $$;

-- worker: claim one ready job (or reclaim one whose lease expired) across cases
CREATE OR REPLACE FUNCTION work.claim_job(p_types text[], p_lease interval DEFAULT '2 minutes')
RETURNS TABLE (job_id uuid, case_id uuid, job_type text, payload jsonb, lease_token uuid, attempts integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = work, pg_temp AS $$
DECLARE j work.jobs; tok uuid := gen_random_uuid();
BEGIN
  IF NOT pg_has_role(session_user, 'ct_worker', 'MEMBER') THEN RAISE EXCEPTION 'workers only' USING ERRCODE = 'CT403'; END IF;
  SELECT * INTO j FROM work.jobs x
   WHERE x.job_type = ANY (p_types)
     AND ((x.status IN ('QUEUED','RETRY_WAIT') AND x.next_run_at <= now())
          OR (x.status IN ('LEASED','RUNNING') AND x.lease_until < now()))
   ORDER BY x.next_run_at FOR UPDATE SKIP LOCKED LIMIT 1;
  IF NOT FOUND THEN RETURN; END IF;
  IF j.attempts >= j.max_attempts THEN
    UPDATE work.jobs SET status = 'DEAD_LETTER', lease_token = NULL, lease_until = NULL, last_error_code = 'MAX_ATTEMPTS' WHERE work.jobs.job_id = j.job_id;
    RETURN;
  END IF;
  UPDATE work.jobs SET status = 'LEASED', lease_token = tok, lease_until = now() + p_lease, attempts = j.attempts + 1
   WHERE work.jobs.job_id = j.job_id;
  RETURN QUERY SELECT j.job_id, j.case_id, j.job_type, j.payload, tok, j.attempts + 1;
END $$;

-- worker: must be the LAST statement of the transaction that wrote the job's business results.
-- If the lease was lost it raises, which rolls back every business write in the same transaction.
CREATE OR REPLACE FUNCTION work.complete_job(p_job uuid, p_token uuid, p_outcome text, p_error text DEFAULT NULL)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = work, pg_temp AS $$
DECLARE j work.jobs;
BEGIN
  SELECT * INTO j FROM work.jobs WHERE job_id = p_job FOR UPDATE;
  IF j.status NOT IN ('LEASED','RUNNING') OR j.lease_token IS DISTINCT FROM p_token OR j.lease_until <= now() THEN
    RAISE EXCEPTION 'lease lost for job %', p_job USING ERRCODE = 'CT409';
  END IF;
  UPDATE work.jobs SET
    status = CASE p_outcome WHEN 'COMPLETE' THEN 'COMPLETE' WHEN 'RETRY' THEN 'RETRY_WAIT' ELSE 'FAILED' END,
    lease_token = NULL, lease_until = NULL, last_error_code = p_error,
    next_run_at = CASE WHEN p_outcome = 'RETRY' THEN now() + (interval '10 seconds' * power(2, j.attempts)) ELSE next_run_at END,
    completed_at = CASE WHEN p_outcome = 'COMPLETE' THEN now() END
   WHERE job_id = p_job;
END $$;

CREATE OR REPLACE FUNCTION work.heartbeat(p_job uuid, p_token uuid, p_lease interval DEFAULT '2 minutes')
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = work, pg_temp AS $$
BEGIN
  UPDATE work.jobs SET lease_until = now() + p_lease, status = 'RUNNING'
   WHERE job_id = p_job AND lease_token = p_token AND lease_until > now() AND status IN ('LEASED','RUNNING');
  IF NOT FOUND THEN RAISE EXCEPTION 'lease lost for job %', p_job USING ERRCODE = 'CT409'; END IF;
END $$;

-- reconciler: abandoned SUBMITTING -> UNKNOWN, hold the thread, finish any waiting pause
CREATE OR REPLACE FUNCTION chat.reap_abandoned_dispatches(grace interval DEFAULT '15 seconds') RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = chat, control, audit, pg_temp AS $$
DECLARE d record; n int := 0;
BEGIN
  FOR d IN SELECT * FROM chat.dispatches WHERE status = 'SUBMITTING' AND lease_until < now() - grace FOR UPDATE SKIP LOCKED LOOP
    UPDATE chat.dispatches SET status = 'UNKNOWN', reconcile_note = 'lease expired during submission' WHERE dispatch_id = d.dispatch_id;
    UPDATE chat.threads SET automation_hold = true, hold_reason = 'dispatch outcome unknown' WHERE thread_id = d.thread_id;
    PERFORM audit.emit(d.case_id, 'dispatch.updated', jsonb_build_object('dispatch_id', d.dispatch_id, 'status', 'UNKNOWN'));
    PERFORM control.complete_pause(d.engagement_id);
    n := n + 1;
  END LOOP;
  RETURN n;
END $$;

CREATE OR REPLACE FUNCTION control.expire_engagements() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = control, pg_temp AS $$
DECLARE n int;
BEGIN
  WITH x AS (UPDATE control.engagements SET mode = 'EXPIRED', epoch = epoch + 1, updated_at = now()
              WHERE expires_at <= now() AND mode NOT IN ('TERMINATED','EXPIRED') RETURNING engagement_id)
  SELECT count(*) INTO n FROM x;
  RETURN n;
END $$;

-- cross-case matches (PS B(g)(4)): exact and weak matches in OTHER cases of the same tenant and workspace,
-- shown only for cases the caller can open (member) or to supervisors. Matches never imply identity.
CREATE OR REPLACE FUNCTION intel.cross_case_matches(p_observation uuid, p_min_similarity real DEFAULT 0.6)
RETURNS TABLE (other_case_id uuid, other_case_ref text, other_observation_id uuid, obs_type text, normalized_value text, strength text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = intel, control, pg_temp AS $$
  WITH me AS (
    SELECT o.*, c.tenant_id, c.workspace FROM intel.observations o JOIN control.cases c ON c.case_id = o.case_id
     WHERE o.observation_id = p_observation AND control.case_visible(o.case_id) AND o.normalized_value IS NOT NULL)
  SELECT o2.case_id, c2.case_ref, o2.observation_id, o2.obs_type, o2.normalized_value,
         CASE WHEN o2.normalized_value = me.normalized_value THEN 'exact' ELSE 'weak' END
    FROM me
    JOIN intel.observations o2 ON o2.obs_type = me.obs_type AND o2.case_id <> me.case_id
     AND o2.review_state NOT IN ('REJECTED','SUPERSEDED') AND o2.polarity = 'affirmed'
     AND (o2.normalized_value = me.normalized_value OR public.similarity(o2.normalized_value, me.normalized_value) >= p_min_similarity)
    JOIN control.cases c2 ON c2.case_id = o2.case_id AND c2.tenant_id = me.tenant_id AND c2.workspace = me.workspace
   WHERE control.user_role() = 'supervisor'
      OR EXISTS (SELECT 1 FROM control.case_members m JOIN control.users u ON u.user_id = m.user_id
                  WHERE m.case_id = o2.case_id AND m.user_id = control.current_user_id() AND m.revoked_at IS NULL AND u.disabled_at IS NULL);
$$;

-- =====================================================================
-- append-only tables
-- =====================================================================
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['control.engagement_commands','intel.observation_sources','intel.observation_reviews',
                           'intel.link_support','intel.link_reviews','chat.proposal_reviews','chat.delivery_events',
                           'reports.snapshot_inputs','reports.snapshot_items','reports.exports','audit.journal','audit.ui_events'] LOOP
    EXECUTE format('CREATE TRIGGER no_change BEFORE UPDATE OR DELETE ON %s FOR EACH ROW EXECUTE FUNCTION audit.forbid_change()', t);
  END LOOP;
END $$;

-- =====================================================================
-- row-level security
-- =====================================================================
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
      'control.case_leads','control.test_participants','control.engagements','control.engagement_commands','control.thread_routes',
      'work.inbox','work.jobs','work.agent_runs',
      'chat.accounts','chat.threads','chat.turns','chat.summaries','chat.proposals','chat.proposal_reviews',
      'chat.dispatches','chat.dispatch_attempts','chat.delivery_events',
      'intel.extractions','intel.observations','intel.observation_sources','intel.observation_reviews','intel.links',
      'intel.link_versions','intel.link_support','intel.link_reviews','intel.assessments','intel.assessment_support',
      'intel.account_profile_versions','intel.remarks',
      'reports.snapshots','reports.snapshot_inputs','reports.snapshot_items','reports.report_versions','reports.exports',
      'audit.ui_events'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY case_read ON %s FOR SELECT USING (control.case_visible(case_id))', t);
    EXECUTE format('CREATE POLICY case_insert ON %s FOR INSERT WITH CHECK (control.case_writable(case_id))', t);
    EXECUTE format('CREATE POLICY case_update ON %s FOR UPDATE USING (control.case_writable(case_id)) WITH CHECK (control.case_writable(case_id))', t);
  END LOOP;
END $$;

ALTER TABLE control.case_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE control.case_members FORCE ROW LEVEL SECURITY;
CREATE POLICY members_read ON control.case_members FOR SELECT USING (control.case_visible(case_id));

ALTER TABLE control.cases ENABLE ROW LEVEL SECURITY;
ALTER TABLE control.cases FORCE ROW LEVEL SECURITY;
CREATE POLICY cases_read ON control.cases FOR SELECT USING (control.is_service() OR control.member_role(case_id) IS NOT NULL);

ALTER TABLE control.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE control.users FORCE ROW LEVEL SECURITY;
CREATE POLICY users_read ON control.users FOR SELECT USING (control.is_service() OR tenant_id = control.current_tenant());

ALTER TABLE channel.connections ENABLE ROW LEVEL SECURITY;
ALTER TABLE channel.connections FORCE ROW LEVEL SECURITY;
CREATE POLICY conn_read ON channel.connections FOR SELECT USING (control.is_service() OR tenant_id = control.current_tenant());
CREATE POLICY conn_write ON channel.connections FOR INSERT WITH CHECK (tenant_id = control.current_tenant() AND control.user_role() IN ('supervisor','admin'));
CREATE POLICY conn_update ON channel.connections FOR UPDATE
  USING (control.is_service() OR (tenant_id = control.current_tenant() AND control.user_role() IN ('supervisor','admin')))
  WITH CHECK (control.is_service() OR (tenant_id = control.current_tenant() AND control.user_role() IN ('supervisor','admin')));
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['channel.capabilities','channel.verification_runs','channel.poll_cursors'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY via_connection ON %s USING (EXISTS (SELECT 1 FROM channel.connections c WHERE c.connection_id = %s.connection_id)) WITH CHECK (EXISTS (SELECT 1 FROM channel.connections c WHERE c.connection_id = %s.connection_id))', t, t, t);
  END LOOP;
END $$;

ALTER TABLE audit.journal ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit.journal FORCE ROW LEVEL SECURITY;
CREATE POLICY journal_read ON audit.journal FOR SELECT USING (control.case_visible(case_id));

-- =====================================================================
-- privileges
-- =====================================================================
REVOKE ALL ON ALL TABLES IN SCHEMA control, channel, work, chat, intel, reports, audit FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA control, channel, work, chat, intel, reports, audit FROM PUBLIC;
GRANT USAGE ON SCHEMA control, channel, work, chat, intel, reports, audit TO ct_api, ct_service, ct_capture_lookup, ct_definer;
GRANT USAGE, CREATE ON SCHEMA workflow TO ct_worker;

-- definer owner: full DML (functions are narrow; role cannot log in)
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA control, channel, work, chat, intel, reports, audit TO ct_definer;

-- predicate helpers usable by everyone that touches RLS tables
GRANT EXECUTE ON FUNCTION control.current_user_id(), control.current_case_id(), control.is_service(),
  control.member_role(uuid), control.user_role(), control.current_tenant(), control.case_visible(uuid),
  control.case_writable(uuid), control.engagement_lock(uuid), control.send_gate_state(uuid, uuid),
  audit.emit(uuid, text, jsonb), audit.log(uuid, text, text, text, jsonb), chat.proposal_gate(uuid, uuid[])
  TO ct_api, ct_service, ct_definer;

-- capture: two lookup functions only, no tables
GRANT EXECUTE ON FUNCTION control.resolve_route(uuid, text), control.resolve_connection(uuid) TO ct_capture_lookup;

-- API
GRANT SELECT ON ALL TABLES IN SCHEMA control, channel, chat, intel, reports, audit TO ct_api;
REVOKE SELECT ON control.users FROM ct_api;
GRANT SELECT (user_id, tenant_id, email, display_name, role, disabled_at) ON control.users TO ct_api;   -- no password_hash
GRANT SELECT ON work.jobs, work.agent_runs, work.inbox TO ct_api;
GRANT INSERT ON control.case_leads, control.test_participants, control.engagements, control.thread_routes,
                chat.proposal_reviews, chat.proposals, chat.dispatches,
                intel.observations, intel.observation_sources, intel.observation_reviews, intel.link_reviews, intel.remarks,
                reports.snapshots, reports.snapshot_inputs, reports.snapshot_items, reports.report_versions, reports.exports,
                work.jobs, channel.connections, channel.capabilities, channel.verification_runs TO ct_api;
GRANT UPDATE (status, valid_to) ON control.thread_routes TO ct_api;
GRANT UPDATE (review_state) ON intel.observations, intel.assessments, intel.account_profile_versions TO ct_api;
GRANT UPDATE (status) ON intel.link_versions, chat.proposals, reports.snapshots TO ct_api;
GRANT UPDATE (status, reconciled_by, reconcile_note) ON chat.dispatches TO ct_api;
GRANT UPDATE (released_by, released_at, rendered_ref, content_sha256) ON reports.report_versions TO ct_api;
GRANT UPDATE ON channel.connections, channel.capabilities TO ct_api;
GRANT EXECUTE ON FUNCTION control.auth_lookup(text), control.create_case(uuid, text, text, text, text, text),
  control.grant_membership(uuid, uuid, text), control.revoke_membership(uuid, uuid),
  control.engagement_command(uuid, text, integer, text, bytea, text), control.revoke_consent(uuid, text),
  control.complete_pause(uuid), intel.cross_case_matches(uuid, real) TO ct_api;

-- services (read everything in their case context)
GRANT SELECT ON ALL TABLES IN SCHEMA control, channel, work, chat, intel, reports, audit TO ct_service;
REVOKE SELECT ON control.users FROM ct_service;
GRANT SELECT (user_id, tenant_id, email, display_name, role, disabled_at) ON control.users TO ct_service;

-- relay and worker: write processing results; never authorization
GRANT INSERT, UPDATE ON work.inbox, work.jobs, work.agent_runs, chat.accounts, chat.threads, chat.turns, chat.summaries,
  chat.proposals, intel.extractions, intel.observations, intel.observation_sources, intel.links, intel.link_versions,
  intel.link_support, intel.assessments, intel.assessment_support, intel.account_profile_versions,
  reports.snapshots, reports.snapshot_inputs, reports.snapshot_items, reports.report_versions TO ct_relay, ct_worker;
GRANT INSERT, UPDATE ON channel.poll_cursors TO ct_relay, ct_worker;
GRANT UPDATE (last_inbound_at, last_error, last_checked_at) ON channel.connections TO ct_relay, ct_worker;
GRANT EXECUTE ON FUNCTION work.claim_job(text[], interval), work.complete_job(uuid, uuid, text, text),
  work.heartbeat(uuid, uuid, interval), chat.reap_abandoned_dispatches(interval), control.expire_engagements(),
  control.complete_pause(uuid) TO ct_worker;

-- dispatcher: record outcomes; never authorization
GRANT INSERT, UPDATE ON chat.dispatches, chat.dispatch_attempts TO ct_dispatcher;
GRANT INSERT ON chat.delivery_events TO ct_dispatcher;
GRANT UPDATE (status) ON chat.proposals TO ct_dispatcher;
GRANT UPDATE (automation_hold, hold_reason) ON chat.threads TO ct_dispatcher;
GRANT UPDATE (last_outbound_at, last_error) ON channel.connections TO ct_dispatcher;
GRANT EXECUTE ON FUNCTION control.complete_pause(uuid) TO ct_dispatcher;

GRANT SELECT ON work.event_routing, chat.dispatch_transitions TO ct_api, ct_service, ct_definer;

-- definer functions are owned by ct_definer (BYPASSRLS, NOLOGIN), not by the superuser applying this file
DO $$
DECLARE f text;
BEGIN
  FOREACH f IN ARRAY ARRAY[
    'control.member_role(uuid)','control.user_role()','control.current_tenant()','control.auth_lookup(text)',
    'control.send_gate_state(uuid, uuid)','control.resolve_route(uuid, text)','control.resolve_connection(uuid)',
    'control.create_case(uuid, text, text, text, text, text)','control.grant_membership(uuid, uuid, text)',
    'control.revoke_membership(uuid, uuid)','control.complete_pause(uuid)',
    'control.engagement_command(uuid, text, integer, text, bytea, text)','control.revoke_consent(uuid, text)',
    'control.expire_engagements()','work.claim_job(text[], interval)','work.complete_job(uuid, uuid, text, text)',
    'work.heartbeat(uuid, uuid, interval)','work.external_model_guard()','chat.reap_abandoned_dispatches(interval)',
    'intel.cross_case_matches(uuid, real)','audit.emit(uuid, text, jsonb)','audit.log(uuid, text, text, text, jsonb)'] LOOP
    EXECUTE format('ALTER FUNCTION %s OWNER TO ct_definer', f);
  END LOOP;
END $$;
GRANT EXECUTE ON FUNCTION control.engagement_lock(uuid), control.current_user_id(), control.current_case_id(),
  control.is_service(), control.case_visible(uuid), control.complete_pause(uuid), audit.emit(uuid, text, jsonb),
  audit.log(uuid, text, text, text, jsonb), control.member_role(uuid), control.current_tenant(), control.user_role()
  TO ct_definer;

COMMIT;
