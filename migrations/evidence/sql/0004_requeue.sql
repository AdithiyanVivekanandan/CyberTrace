-- evidence_db: the relay's sweep queues an event again if its outbox row is missing.
GRANT INSERT ON transport.outbox TO ct_relay;
