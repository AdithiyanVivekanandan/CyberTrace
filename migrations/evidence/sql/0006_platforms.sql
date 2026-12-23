-- evidence_db: what the second platform needs. IDs and times only, never text.

-- The relay reads which delivery status an event is from its provider key.
GRANT SELECT (provider_event_id) ON capture.events TO ct_relay;

-- The dispatcher works out whether the platform's reply window is still open.
GRANT SELECT (provider_time) ON capture.events TO ct_capture;
