-- case_db: three more narrow functions for capture. It still cannot read any table.

-- Says why a thread has no route: true if it had one that ended, false if it never had one.
CREATE FUNCTION control.thread_had_route(p_connection uuid, p_thread_ref text) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = control, pg_temp AS $$
  SELECT EXISTS (
    SELECT 1 FROM control.thread_routes r
      JOIN control.engagements e ON e.engagement_id = r.engagement_id
      JOIN control.test_participants p ON p.participant_id = e.participant_id
     WHERE r.connection_id = p_connection AND r.provider_thread_ref = p_thread_ref
       AND (r.status = 'revoked' OR e.mode IN ('TERMINATED', 'EXPIRED') OR e.expires_at <= now()
            OR p.revoked_at IS NOT NULL));
$$;

-- Where polling continues, or nothing if the cursor is too old. Telegram restarts its numbers at
-- random after a week without updates. An old, higher cursor would then drop new messages.
CREATE FUNCTION channel.poll_cursor(p_connection uuid) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = channel, pg_temp AS $$
  SELECT cursor FROM channel.poll_cursors
   WHERE connection_id = p_connection AND updated_at > now() - interval '6 days';
$$;

-- Called only after the evidence is committed.
CREATE FUNCTION channel.move_poll_cursor(p_connection uuid, p_cursor text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = channel, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM channel.connections
                  WHERE connection_id = p_connection AND receive_mode = 'polling') THEN
    RAISE EXCEPTION 'this connection is not polled' USING ERRCODE = 'CT403';
  END IF;
  INSERT INTO channel.poll_cursors (connection_id, cursor) VALUES (p_connection, p_cursor)
  ON CONFLICT (connection_id) DO UPDATE SET cursor = EXCLUDED.cursor, updated_at = now();
END $$;

ALTER FUNCTION control.thread_had_route(uuid, text) OWNER TO ct_definer;
ALTER FUNCTION channel.poll_cursor(uuid) OWNER TO ct_definer;
ALTER FUNCTION channel.move_poll_cursor(uuid, text) OWNER TO ct_definer;
REVOKE ALL ON FUNCTION control.thread_had_route(uuid, text), channel.poll_cursor(uuid),
  channel.move_poll_cursor(uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.thread_had_route(uuid, text), channel.poll_cursor(uuid),
  channel.move_poll_cursor(uuid, text) TO ct_capture_lookup;
