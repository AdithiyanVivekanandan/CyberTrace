-- case_db revision 4: uploads, approved sources, new job and agent types, sessions, idempotency keys,
-- page numbers on sources, and one correlation run per case at a time.

-- ---------- uploads ----------
ALTER TABLE channel.connections
  DROP CONSTRAINT connections_provider_check,
  ADD CONSTRAINT connections_provider_check CHECK (provider IN
    ('telegram','whatsapp','messenger','instagram','x','website','simulated','upload')),
  DROP CONSTRAINT connections_receive_mode_check,
  ADD CONSTRAINT connections_receive_mode_check CHECK (receive_mode IN
    ('webhook','polling','browser','fixture','upload')),
  ADD CONSTRAINT connections_upload_mode_ck CHECK ((provider = 'upload') = (receive_mode = 'upload'));

-- ---------- job types and agents ----------
ALTER TABLE work.jobs
  DROP CONSTRAINT jobs_job_type_check,
  ADD CONSTRAINT jobs_job_type_check CHECK (job_type IN
    ('conversation','extraction','correlation','profile','report','reconcile',
     'document_extraction','source_fetch','browser_session'));

ALTER TABLE work.agent_runs
  DROP CONSTRAINT agent_runs_agent_check,
  ADD CONSTRAINT agent_runs_agent_check CHECK (agent IN
    ('conversation','extraction','intelligence','profiling',
     'document_analysis','collection','communication_analysis','browser_navigator'));

-- ---------- document findings are observations whose source has a page ----------
ALTER TABLE intel.observation_sources
  ADD COLUMN source_kind text NOT NULL DEFAULT 'message'
    CONSTRAINT observation_sources_kind_ck CHECK (source_kind IN ('message','document','web_page')),
  ADD COLUMN page integer,
  ADD CONSTRAINT observation_sources_page_ck CHECK (
    CASE WHEN source_kind = 'document' THEN page IS NOT NULL AND page >= 1 ELSE page IS NULL END);

-- ---------- approved sources ----------
CREATE TABLE control.approved_sources (
  source_id    uuid PRIMARY KEY,
  case_id      uuid NOT NULL REFERENCES control.cases,
  url          text CHECK (url ~ '^https?://[^[:space:]]+$' AND char_length(url) <= 2048),
  source_ref   text CHECK (char_length(source_ref) BETWEEN 1 AND 500),
  scope        text NOT NULL CHECK (scope IN ('page','site')),
  requested_by uuid NOT NULL REFERENCES control.users,
  requested_at timestamptz NOT NULL DEFAULT now(),
  approved_by  uuid REFERENCES control.users,
  approved_at  timestamptz,
  revoked_by   uuid REFERENCES control.users,
  revoked_at   timestamptz,
  UNIQUE (case_id, source_id),
  CONSTRAINT approved_sources_one_target_ck CHECK (num_nonnulls(url, source_ref) = 1),
  CONSTRAINT approved_sources_approval_ck CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
  CONSTRAINT approved_sources_revocation_ck CHECK ((revoked_by IS NULL) = (revoked_at IS NULL))
);
ALTER TABLE control.approved_sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE control.approved_sources FORCE ROW LEVEL SECURITY;
CREATE POLICY source_read ON control.approved_sources FOR SELECT USING (control.case_visible(case_id));
CREATE POLICY source_request ON control.approved_sources FOR INSERT WITH CHECK (
  control.case_writable(case_id) AND requested_by = control.current_user_id());
-- The columns that approve or revoke are left out, so a request can never approve itself.
GRANT INSERT (source_id, case_id, url, source_ref, scope, requested_by) ON control.approved_sources TO ct_api;
GRANT SELECT ON control.approved_sources TO ct_api, ct_service;
GRANT SELECT, UPDATE ON control.approved_sources TO ct_definer;

CREATE FUNCTION control.approve_source(p_source uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = control, pg_temp AS $$
DECLARE s control.approved_sources;
BEGIN
  SELECT * INTO s FROM control.approved_sources WHERE source_id = p_source FOR UPDATE;
  IF control.member_role(s.case_id) IS DISTINCT FROM 'lead' THEN
    RAISE EXCEPTION 'only the case lead can approve a source' USING ERRCODE = 'CT403';
  END IF;
  IF s.approved_at IS NOT NULL OR s.revoked_at IS NOT NULL THEN
    RAISE EXCEPTION 'source is already approved or revoked' USING ERRCODE = 'CT422';
  END IF;
  UPDATE control.approved_sources SET approved_by = control.current_user_id(), approved_at = now()
   WHERE source_id = p_source;
  PERFORM audit.log(s.case_id, 'source.approve', 'source', p_source::text);
END $$;

CREATE FUNCTION control.revoke_source(p_source uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = control, pg_temp AS $$
DECLARE s control.approved_sources;
BEGIN
  SELECT * INTO s FROM control.approved_sources WHERE source_id = p_source FOR UPDATE;
  IF coalesce(control.member_role(s.case_id), 'none') NOT IN ('lead','member') THEN
    RAISE EXCEPTION 'only the case lead or a member can revoke a source' USING ERRCODE = 'CT403';
  END IF;
  IF s.revoked_at IS NOT NULL THEN
    RAISE EXCEPTION 'source is already revoked' USING ERRCODE = 'CT422';
  END IF;
  UPDATE control.approved_sources SET revoked_by = control.current_user_id(), revoked_at = now()
   WHERE source_id = p_source;
  PERFORM audit.log(s.case_id, 'source.revoke', 'source', p_source::text);
END $$;

-- ---------- login sessions ----------
-- A session is looked up before any user is known, so no runtime role can touch the table itself.
CREATE TABLE control.sessions (
  token_sha256 bytea PRIMARY KEY CHECK (octet_length(token_sha256) = 32),
  user_id      uuid NOT NULL REFERENCES control.users,
  created_at   timestamptz NOT NULL DEFAULT now(),
  last_seen_at timestamptz NOT NULL DEFAULT now(),
  idle_timeout interval NOT NULL CHECK (idle_timeout > interval '0'),
  expires_at   timestamptz NOT NULL,
  revoked_at   timestamptz,
  CHECK (expires_at > created_at)
);
CREATE INDEX sessions_user_ix ON control.sessions (user_id);
ALTER TABLE control.sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE control.sessions FORCE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, UPDATE, DELETE ON control.sessions TO ct_definer;

-- The API calls this only after checking the password. It also removes the user's dead sessions.
CREATE FUNCTION control.create_session(p_token_sha256 bytea, p_user uuid, p_idle interval, p_lifetime interval)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = control, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM control.users WHERE user_id = p_user AND disabled_at IS NULL) THEN
    RAISE EXCEPTION 'unknown or disabled user' USING ERRCODE = 'CT403';
  END IF;
  DELETE FROM control.sessions WHERE user_id = p_user
     AND (revoked_at IS NOT NULL OR expires_at <= now() OR last_seen_at + idle_timeout <= now());
  INSERT INTO control.sessions (token_sha256, user_id, idle_timeout, expires_at)
  VALUES (p_token_sha256, p_user, p_idle, now() + p_lifetime);
END $$;

-- Returns the enabled user of a live session, or no row. Activity is recorded at most once a minute.
CREATE FUNCTION control.resolve_session(p_token_sha256 bytea)
RETURNS TABLE (user_id uuid, tenant_id uuid, email text, display_name text, role text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = control, pg_temp AS $$
BEGIN
  UPDATE control.sessions s SET last_seen_at = now()
   WHERE s.token_sha256 = p_token_sha256 AND s.revoked_at IS NULL AND s.expires_at > now()
     AND s.last_seen_at + s.idle_timeout > now()
     AND s.last_seen_at < now() - least(interval '1 minute', s.idle_timeout / 2);
  RETURN QUERY
    SELECT u.user_id, u.tenant_id, u.email, u.display_name, u.role
      FROM control.sessions s JOIN control.users u ON u.user_id = s.user_id
     WHERE s.token_sha256 = p_token_sha256 AND s.revoked_at IS NULL AND s.expires_at > now()
       AND s.last_seen_at + s.idle_timeout > now() AND u.disabled_at IS NULL;
END $$;

CREATE FUNCTION control.revoke_session(p_token_sha256 bytea) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = control, pg_temp AS $$
  UPDATE control.sessions SET revoked_at = now() WHERE token_sha256 = p_token_sha256 AND revoked_at IS NULL;
$$;

-- ---------- idempotency keys ----------
-- The row is inserted first, in the command's own transaction. A second identical request waits for
-- that transaction, then finds the stored response. A crash removes the row together with the command.
CREATE TABLE control.idempotency_keys (
  user_id         uuid NOT NULL REFERENCES control.users,
  command         text NOT NULL CHECK (char_length(command) BETWEEN 1 AND 100),
  key             text NOT NULL CHECK (char_length(key) BETWEEN 1 AND 200),
  request_sha256  bytea NOT NULL CHECK (octet_length(request_sha256) = 32),
  response_status integer CHECK (response_status BETWEEN 200 AND 299),
  response_body   jsonb,
  created_at      timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, command, key),
  CHECK ((response_status IS NULL) = (response_body IS NULL))
);
ALTER TABLE control.idempotency_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE control.idempotency_keys FORCE ROW LEVEL SECURITY;
CREATE POLICY own_read ON control.idempotency_keys FOR SELECT USING (user_id = control.current_user_id());
CREATE POLICY own_insert ON control.idempotency_keys FOR INSERT WITH CHECK (user_id = control.current_user_id());
CREATE POLICY own_finish ON control.idempotency_keys FOR UPDATE
  USING (user_id = control.current_user_id() AND response_status IS NULL)
  WITH CHECK (user_id = control.current_user_id());
GRANT SELECT, INSERT, UPDATE (response_status, response_body) ON control.idempotency_keys TO ct_api;

-- ---------- one correlation run per case at a time ----------
CREATE FUNCTION work.correlation_running(p_case uuid, p_except uuid) RETURNS boolean
LANGUAGE sql STABLE SET search_path = work, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM work.jobs WHERE case_id = p_case AND job_type = 'correlation'
     AND job_id <> p_except AND status IN ('LEASED','RUNNING') AND lease_until >= now());
$$;
CREATE INDEX jobs_running_correlation_ix ON work.jobs (case_id)
  WHERE job_type = 'correlation' AND status IN ('LEASED','RUNNING');

-- As in revision 3, plus the correlation rule. The loop runs again only when another worker is
-- claiming, or has just claimed, a correlation job of the same case. That case is then skipped.
CREATE OR REPLACE FUNCTION work.claim_job(p_types text[], p_lease interval DEFAULT '2 minutes')
RETURNS TABLE (job_id uuid, case_id uuid, job_type text, payload jsonb, lease_token uuid, attempts integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = work, pg_temp AS $$
DECLARE j work.jobs; tok uuid := gen_random_uuid(); busy uuid[] := '{}';
BEGIN
  IF NOT pg_has_role(session_user, 'ct_worker', 'MEMBER') THEN RAISE EXCEPTION 'workers only' USING ERRCODE = 'CT403'; END IF;
  LOOP
    SELECT * INTO j FROM work.jobs x
     WHERE x.job_type = ANY (p_types)
       AND ((x.status IN ('QUEUED','RETRY_WAIT') AND x.next_run_at <= now())
            OR (x.status IN ('LEASED','RUNNING') AND x.lease_until < now()))
       AND (x.job_type <> 'correlation'
            OR NOT (x.case_id = ANY (busy) OR work.correlation_running(x.case_id, x.job_id)))
     ORDER BY x.next_run_at FOR UPDATE SKIP LOCKED LIMIT 1;
    IF NOT FOUND THEN RETURN; END IF;
    EXIT WHEN j.job_type <> 'correlation'
      OR (pg_try_advisory_xact_lock(hashtext('work.correlation'), hashtext(j.case_id::text))
          AND NOT work.correlation_running(j.case_id, j.job_id));
    busy := busy || j.case_id;
  END LOOP;
  IF j.attempts >= j.max_attempts THEN
    UPDATE work.jobs SET status = 'DEAD_LETTER', lease_token = NULL, lease_until = NULL, last_error_code = 'MAX_ATTEMPTS' WHERE work.jobs.job_id = j.job_id;
    RETURN;
  END IF;
  UPDATE work.jobs SET status = 'LEASED', lease_token = tok, lease_until = now() + p_lease, attempts = j.attempts + 1
   WHERE work.jobs.job_id = j.job_id;
  RETURN QUERY SELECT j.job_id, j.case_id, j.job_type, j.payload, tok, j.attempts + 1;
END $$;

-- ---------- function owners and callers ----------
ALTER FUNCTION control.approve_source(uuid) OWNER TO ct_definer;
ALTER FUNCTION control.revoke_source(uuid) OWNER TO ct_definer;
ALTER FUNCTION control.create_session(bytea, uuid, interval, interval) OWNER TO ct_definer;
ALTER FUNCTION control.resolve_session(bytea) OWNER TO ct_definer;
ALTER FUNCTION control.revoke_session(bytea) OWNER TO ct_definer;
REVOKE ALL ON FUNCTION control.approve_source(uuid), control.revoke_source(uuid),
  control.create_session(bytea, uuid, interval, interval), control.resolve_session(bytea),
  control.revoke_session(bytea), work.correlation_running(uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.approve_source(uuid), control.revoke_source(uuid),
  control.create_session(bytea, uuid, interval, interval), control.resolve_session(bytea),
  control.revoke_session(bytea) TO ct_api;
GRANT EXECUTE ON FUNCTION work.correlation_running(uuid, uuid) TO ct_definer;
