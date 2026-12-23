-- evidence_db: the API may not read events, so it needs this to name the receipt of one event.
-- Whether the receipt may be downloaded is still decided by receipt_for_case.
CREATE FUNCTION capture.receipt_of_event(eid uuid, cid uuid) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = capture, pg_temp AS $$
  SELECT first_receipt_id FROM capture.events WHERE event_id = eid AND case_id = cid;
$$;
ALTER FUNCTION capture.receipt_of_event(uuid, uuid) OWNER TO ct_evidence_owner;
REVOKE ALL ON FUNCTION capture.receipt_of_event(uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION capture.receipt_of_event(uuid, uuid) TO ct_evidence_download;
