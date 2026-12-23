-- case_db: what the second platform needs.

-- Capture must know which account a connection is for. One app can have several numbers or pages,
-- and all of them post to one address. The result gains a column, so the function is made again.
DROP FUNCTION control.resolve_connection(uuid);
CREATE FUNCTION control.resolve_connection(p_connection uuid)
RETURNS TABLE (tenant_id uuid, provider text, environment text, receive_mode text, auth_state text,
               secret_ref text, account_ref text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = channel, pg_temp AS $$
  SELECT tenant_id, provider, environment, receive_mode, auth_state, secret_ref, account_ref
    FROM channel.connections WHERE connection_id = p_connection;
$$;
ALTER FUNCTION control.resolve_connection(uuid) OWNER TO ct_definer;
REVOKE ALL ON FUNCTION control.resolve_connection(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.resolve_connection(uuid) TO ct_capture_lookup;

-- The relay records that a sent message was delivered or read. The dispatch guard still decides
-- which moves are allowed, and an UNKNOWN dispatch is still resolved only by an investigator.
GRANT INSERT ON chat.delivery_events TO ct_relay;
GRANT UPDATE (status) ON chat.dispatches TO ct_relay;
