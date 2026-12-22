-- case_db: what the relay needs to route every kind of event.

-- The type of job that extracts from an event. Documents have their own agent.
ALTER TABLE work.event_routing ADD COLUMN extraction_job text NOT NULL DEFAULT 'extraction'
  CONSTRAINT event_routing_extraction_job_ck CHECK (extraction_job IN ('extraction','document_extraction'));

-- Simulated edits and deletions behave like real ones. A document is analysed once, when an
-- investigator uploads it; its extracted text comes back as a system event.
INSERT INTO work.event_routing (kind, origin, conversation, extraction, extraction_job) VALUES
  ('message_edited', 'simulation', 'reevaluate_if_latest', 'reprocess_revision', 'extraction'),
  ('message_deleted', 'simulation', 'invalidate_drafts', 'flag_findings', 'extraction'),
  ('document_uploaded', 'investigator', 'none', 'run', 'document_extraction'),
  ('document_uploaded', 'system', 'none', 'none', 'extraction');

-- The flag on findings whose message was deleted later. The finding and its evidence stay.
ALTER TABLE intel.observations ADD COLUMN source_deleted_at timestamptz;

-- Which of these events never arrived. The sweep has no case, so it cannot read work.inbox.
CREATE FUNCTION work.missing_events(p_tenants uuid[], p_events uuid[]) RETURNS SETOF uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = work, pg_temp AS $$
  SELECT x.event_id FROM unnest(p_tenants, p_events) AS x(tenant_id, event_id)
   WHERE NOT EXISTS (SELECT 1 FROM work.inbox i WHERE i.tenant_id = x.tenant_id AND i.event_id = x.event_id);
$$;
ALTER FUNCTION work.missing_events(uuid[], uuid[]) OWNER TO ct_definer;
REVOKE ALL ON FUNCTION work.missing_events(uuid[], uuid[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION work.missing_events(uuid[], uuid[]) TO ct_relay;
