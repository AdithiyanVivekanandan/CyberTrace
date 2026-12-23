-- case_db: what sending to a website needs.

-- A chat thread is made by the first message that comes in. On a website the first message is
-- ours, so the route's thread is opened when the route is made.
CREATE FUNCTION chat.open_thread(p_route uuid) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = chat, pg_temp AS $$
  INSERT INTO chat.threads
    (thread_id, case_id, engagement_id, route_id, connection_id, provider_thread_ref)
  SELECT gen_random_uuid(), r.case_id, r.engagement_id, r.route_id, r.connection_id,
         r.provider_thread_ref
    FROM control.thread_routes r
    JOIN channel.connections c ON c.connection_id = r.connection_id
   WHERE r.route_id = p_route AND r.status = 'active' AND c.provider = 'website'
     AND r.case_id = control.current_case_id()
     AND control.member_role(r.case_id) IN ('lead','member')
  ON CONFLICT (route_id) DO NOTHING;
$$;
GRANT INSERT ON chat.threads TO ct_definer;
ALTER FUNCTION chat.open_thread(uuid) OWNER TO ct_definer;
REVOKE ALL ON FUNCTION chat.open_thread(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION chat.open_thread(uuid) TO ct_api;

-- Website sends wait in the same queue as chat messages, behind the same gate.
CREATE OR REPLACE FUNCTION chat.pending_sends(p_limit integer)
RETURNS TABLE (case_id uuid, engagement_id uuid, proposal_id uuid, dispatch_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = chat, pg_temp AS $$
  SELECT w.case_id, w.engagement_id, w.proposal_id, w.dispatch_id FROM (
    SELECT p.case_id, p.engagement_id, p.proposal_id, NULL::uuid AS dispatch_id, p.created_at AS waiting_since
      FROM chat.proposals p
     WHERE p.status = 'ALLOWED' AND p.action = 'draft'
       AND NOT EXISTS (SELECT 1 FROM chat.dispatches d WHERE d.proposal_id = p.proposal_id)
    UNION ALL
    SELECT d.case_id, d.engagement_id, d.proposal_id, d.dispatch_id, d.updated_at
      FROM chat.dispatches d
     WHERE d.status = 'QUEUED'
       -- One that has to wait is looked at again every two seconds, not on every round.
       AND (d.reconcile_note IS NULL OR d.updated_at < now() - interval '2 seconds')
  ) w ORDER BY w.waiting_since LIMIT p_limit;
$$;
