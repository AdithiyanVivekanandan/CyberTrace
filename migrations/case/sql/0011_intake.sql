-- case_db: what capture needs to take in uploaded files and approved web pages.

-- A tenant's connection for uploads or fetched pages, made when first needed. In a simulation
-- case it is a simulated connection, so nothing from such a case is ever labelled real.
CREATE FUNCTION control.intake_connection(p_case uuid, p_provider text)
RETURNS TABLE (connection_id uuid, tenant_id uuid, provider text, environment text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = control, pg_temp AS $$
DECLARE
  c control.cases;
  v_provider text;
  v_mode text;
  v_environment text := 'authorized_test';
  v_state text := 'CONNECTED';
  v_account text;
BEGIN
  IF p_provider NOT IN ('upload','website') THEN
    RAISE EXCEPTION 'not an intake provider' USING ERRCODE = 'CT422';
  END IF;
  SELECT * INTO c FROM control.cases x WHERE x.case_id = p_case AND x.status = 'open';
  IF NOT FOUND THEN
    RETURN;
  END IF;
  v_provider := p_provider;
  v_mode := CASE p_provider WHEN 'upload' THEN 'upload' ELSE 'browser' END;
  v_account := 'intake:' || c.tenant_id;
  IF c.workspace = 'simulation' THEN
    v_provider := 'simulated';
    v_mode := 'fixture';
    v_environment := 'simulated';
    v_state := 'SIMULATED';
    v_account := 'intake-' || p_provider || ':' || c.tenant_id;
  END IF;
  INSERT INTO channel.connections AS n
    (connection_id, tenant_id, provider, label, account_ref, environment, receive_mode, auth_state)
  VALUES (gen_random_uuid(), c.tenant_id, v_provider,
          CASE p_provider WHEN 'upload' THEN 'Uploaded documents' ELSE 'Fetched web pages' END,
          v_account, v_environment, v_mode, v_state)
  ON CONFLICT ON CONSTRAINT connections_provider_account_ref_key DO NOTHING;
  RETURN QUERY SELECT n.connection_id, n.tenant_id, n.provider, n.environment
    FROM channel.connections n
   WHERE n.provider = v_provider AND n.account_ref = v_account AND n.tenant_id = c.tenant_id;
END $$;

-- The address of a source, only while it is approved and not revoked.
CREATE FUNCTION control.approved_source(p_source uuid)
RETURNS TABLE (case_id uuid, url text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = control, pg_temp AS $$
  SELECT s.case_id, s.url FROM control.approved_sources s
    JOIN control.cases c ON c.case_id = s.case_id AND c.status = 'open'
   WHERE s.source_id = p_source AND s.url IS NOT NULL
     AND s.approved_at IS NOT NULL AND s.revoked_at IS NULL;
$$;

GRANT INSERT ON channel.connections TO ct_definer;
ALTER FUNCTION control.intake_connection(uuid, text) OWNER TO ct_definer;
ALTER FUNCTION control.approved_source(uuid) OWNER TO ct_definer;
REVOKE ALL ON FUNCTION control.intake_connection(uuid, text), control.approved_source(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.intake_connection(uuid, text), control.approved_source(uuid)
  TO ct_capture_lookup;
