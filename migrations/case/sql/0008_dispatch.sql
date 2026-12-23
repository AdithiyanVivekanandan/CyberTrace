-- case_db: what the dispatcher needs, and what must happen by itself when a send or an engagement ends.

-- The dispatcher has no case of its own, so it asks here what waits to be sent in any case.
CREATE FUNCTION chat.pending_sends(p_limit integer)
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
     WHERE d.status = 'QUEUED' AND d.kind = 'chat_message'
       -- One that has to wait is looked at again every two seconds, not on every round.
       AND (d.reconcile_note IS NULL OR d.updated_at < now() - interval '2 seconds')
  ) w ORDER BY w.waiting_since LIMIT p_limit;
$$;
ALTER FUNCTION chat.pending_sends(integer) OWNER TO ct_definer;
REVOKE ALL ON FUNCTION chat.pending_sends(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION chat.pending_sends(integer) TO ct_dispatcher;

-- A draft that a newer message overtook is written again.
GRANT INSERT ON work.jobs TO ct_dispatcher;

-- Termination, consent revocation and expiry also stop everything that has not left yet.
CREATE FUNCTION chat.close_ended_engagement() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = chat, pg_temp AS $$
DECLARE r record;
BEGIN
  FOR r IN UPDATE chat.dispatches SET status = 'CANCELED', reconcile_note = 'ENGAGEMENT_ENDED'
            WHERE engagement_id = NEW.engagement_id AND status IN ('QUEUED','PREPARED')
        RETURNING dispatch_id LOOP
    PERFORM audit.emit(NEW.case_id, 'dispatch.updated',
                       jsonb_build_object('dispatch_id', r.dispatch_id, 'status', 'CANCELED'));
  END LOOP;
  FOR r IN UPDATE chat.proposals p SET status = 'STALE'
            WHERE p.engagement_id = NEW.engagement_id AND p.status IN ('DRAFT','NEEDS_REVIEW','ALLOWED')
              AND NOT EXISTS (SELECT 1 FROM chat.dispatches d
                               WHERE d.proposal_id = p.proposal_id AND d.status <> 'CANCELED')
        RETURNING p.proposal_id LOOP
    PERFORM audit.emit(NEW.case_id, 'proposal.updated',
                       jsonb_build_object('proposal_id', r.proposal_id, 'status', 'STALE'));
  END LOOP;
  IF NEW.mode = 'EXPIRED' THEN  -- Commands announce themselves; expiry has no command.
    PERFORM audit.emit(NEW.case_id, 'engagement.changed',
                       jsonb_build_object('engagement_id', NEW.engagement_id, 'mode', NEW.mode, 'epoch', NEW.epoch));
  END IF;
  RETURN NULL;
END $$;
ALTER FUNCTION chat.close_ended_engagement() OWNER TO ct_definer;
REVOKE ALL ON FUNCTION chat.close_ended_engagement() FROM PUBLIC;
CREATE TRIGGER close_ended_engagement AFTER UPDATE OF mode ON control.engagements
  FOR EACH ROW WHEN (NEW.mode IN ('TERMINATED','EXPIRED') AND OLD.mode IS DISTINCT FROM NEW.mode)
  EXECUTE FUNCTION chat.close_ended_engagement();

-- Reconciling the last unknown send of a thread lifts its hold.
CREATE FUNCTION chat.release_hold() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = chat, pg_temp AS $$
BEGIN
  UPDATE chat.threads t SET automation_hold = false, hold_reason = NULL
   WHERE t.thread_id = NEW.thread_id
     AND NOT EXISTS (SELECT 1 FROM chat.dispatches d WHERE d.thread_id = t.thread_id AND d.status = 'UNKNOWN');
  RETURN NULL;
END $$;
ALTER FUNCTION chat.release_hold() OWNER TO ct_definer;
REVOKE ALL ON FUNCTION chat.release_hold() FROM PUBLIC;
CREATE TRIGGER release_hold AFTER UPDATE OF status ON chat.dispatches
  FOR EACH ROW WHEN (OLD.status = 'UNKNOWN' AND NEW.status IN ('ACCEPTED','FAILED'))
  EXECUTE FUNCTION chat.release_hold();
