-- case_db: a live update stream checks its session every second. Unlike resolve_session, this does
-- not start the idle time again, so an unattended screen still logs out.
CREATE FUNCTION control.peek_session(p_token_sha256 bytea)
RETURNS TABLE (user_id uuid, tenant_id uuid, email text, display_name text, role text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = control, pg_temp AS $$
  SELECT u.user_id, u.tenant_id, u.email, u.display_name, u.role
    FROM control.sessions s JOIN control.users u ON u.user_id = s.user_id
   WHERE s.token_sha256 = p_token_sha256 AND s.revoked_at IS NULL AND s.expires_at > now()
     AND s.last_seen_at + s.idle_timeout > now() AND u.disabled_at IS NULL;
$$;
ALTER FUNCTION control.peek_session(bytea) OWNER TO ct_definer;
REVOKE ALL ON FUNCTION control.peek_session(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.peek_session(bytea) TO ct_api;
