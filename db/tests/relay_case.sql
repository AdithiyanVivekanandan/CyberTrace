-- What the relay may do in case_db. Runs after the baseline tests, with testkit and the t_* logins.
\set ON_ERROR_STOP 1
\set QUIET 1
SELECT tenant_id AS known_tenant, event_id AS known_event FROM work.inbox LIMIT 1 \gset
SET SESSION AUTHORIZATION t_relay;
SELECT testkit.ok('Y01 the sweep sees which events never arrived, without a case', (SELECT array_agg(m) = ARRAY['e6000000-0000-0000-0000-000000000001'::uuid]
  FROM work.missing_events(ARRAY[:'known_tenant', :'known_tenant']::uuid[], ARRAY[:'known_event', 'e6000000-0000-0000-0000-000000000001']::uuid[]) m));
SELECT testkit.ok('Y02 but it cannot read them', NOT EXISTS (SELECT 1 FROM work.inbox));
SELECT testkit.expect_error($q$INSERT INTO work.event_routing (kind, origin, conversation, extraction) VALUES ('x', 'bot', 'none', 'none')$q$,
  'Y03 it cannot change the routing', '42501', 'permission denied');
RESET SESSION AUTHORIZATION;
SELECT testkit.expect_error($q$INSERT INTO work.event_routing (kind, origin, conversation, extraction) VALUES ('x', 'bot', 'run', 'none')$q$,
  'Y04 nobody can let the bot answer itself', '23514', 'event_routing_check');
SELECT testkit.expect_error($q$UPDATE work.event_routing SET extraction_job = 'report'$q$,
  'Y05 only an extraction job can extract', '23514', 'event_routing_extraction_job_ck');
SET SESSION AUTHORIZATION t_api;
SELECT testkit.expect_error($q$SELECT work.missing_events('{}', '{}')$q$, 'Y06 only the relay may ask for missing events', '42501', 'permission denied');
RESET SESSION AUTHORIZATION;
