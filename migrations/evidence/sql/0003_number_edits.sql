-- evidence_db: capture numbers the revisions of a message, so it must find earlier events of it.
-- This column holds the platform's message ID, never text.
GRANT SELECT (provider_message_ref) ON capture.events TO ct_capture;
