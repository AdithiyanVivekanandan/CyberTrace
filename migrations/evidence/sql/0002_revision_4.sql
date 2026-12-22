-- evidence_db revision 4: uploaded documents as evidence.

ALTER TABLE capture.receipts
  DROP CONSTRAINT receipts_provider_check,
  ADD CONSTRAINT receipts_provider_check CHECK (provider IN
    ('telegram','whatsapp','messenger','instagram','x','website','simulated','upload'));

ALTER TABLE capture.events
  DROP CONSTRAINT events_kind_check,
  ADD CONSTRAINT events_kind_check CHECK (kind IN (
    'message_received','message_edited','message_deleted','delivery_status',
    'page_snapshot','web_reply_received','outbound_intent','outbound_result','document_uploaded')),
  ADD CONSTRAINT events_upload_kind_ck CHECK (provider <> 'upload' OR kind = 'document_uploaded'),
  -- A route ties a conversation to a case. Documents and pages that an investigator adds to a case
  -- belong to no conversation, so they name the case without a route.
  DROP CONSTRAINT events_routed_ck,
  ADD CONSTRAINT events_routed_ck CHECK (
    (case_id IS NULL) = (route_id IS NULL)
    OR (kind IN ('document_uploaded','page_snapshot')
        AND case_id IS NOT NULL AND route_id IS NULL AND engagement_id IS NULL
        AND origin IN ('investigator','system')));
