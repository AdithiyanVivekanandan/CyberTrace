-- The functions that only capture may call. Runs after the baseline tests, with testkit and the t_* logins.
\set ON_ERROR_STOP 1
\set QUIET 1
\set lead '\'a7000000-0000-0000-0000-000000000001\''
\set case '\'d7000000-0000-0000-0000-000000000001\''
\set polled '\'c7000000-0000-0000-0000-000000000001\''
\set webhook '\'c7000000-0000-0000-0000-000000000002\''
\set engagement '\'e7000000-0000-0000-0000-000000000001\''

INSERT INTO control.tenants (tenant_id, name) VALUES ('17000000-0000-0000-0000-000000000001', 'Capture functions');
INSERT INTO control.users (user_id, tenant_id, email, display_name, password_hash, role)
  VALUES (:lead, '17000000-0000-0000-0000-000000000001', 'lead@t7', 'Lead', 'fake', 'investigator');
INSERT INTO channel.connections (connection_id, tenant_id, provider, label, account_ref, environment, receive_mode) VALUES
  (:polled, '17000000-0000-0000-0000-000000000001', 'telegram', 'x', 't7a', 'authorized_test', 'polling'),
  (:webhook, '17000000-0000-0000-0000-000000000001', 'telegram', 'x', 't7b', 'authorized_test', 'webhook');
INSERT INTO control.cases (case_id, tenant_id, case_ref, title, workspace, created_by)
  VALUES (:case, '17000000-0000-0000-0000-000000000001', 'T7', 'Capture', 'live', :lead);
INSERT INTO control.test_participants (participant_id, case_id, label, consent_ref, consent_at)
  VALUES ('b7000000-0000-0000-0000-000000000001', :case, 'P', 'FORM', now());
INSERT INTO control.engagements (engagement_id, tenant_id, case_id, participant_id, connection_id, objective, expires_at, created_by)
  VALUES (:engagement, '17000000-0000-0000-0000-000000000001', :case, 'b7000000-0000-0000-0000-000000000001', :polled, 'x',
          now() + interval '1 day', :lead);
UPDATE control.engagements SET mode = 'ACTIVE', approved_by = :lead WHERE engagement_id = :engagement;
INSERT INTO control.thread_routes (route_id, case_id, engagement_id, connection_id, provider_thread_ref, created_by)
  VALUES ('f7000000-0000-0000-0000-000000000001', :case, :engagement, :polled, '1001', :lead);

SET SESSION AUTHORIZATION t_cap;
SELECT testkit.ok('W01 a running route has not ended', NOT control.thread_had_route(:polled, '1001'));
SELECT testkit.ok('W02 a stranger never had a route', NOT control.thread_had_route(:polled, '2002'));
SELECT testkit.ok('W03 a new connection has no cursor', channel.poll_cursor(:polled) IS NULL);
SELECT channel.move_poll_cursor(:polled, '900');
SELECT testkit.ok('W04 the cursor is kept', channel.poll_cursor(:polled) = '900');
SELECT channel.move_poll_cursor(:polled, '20');
SELECT testkit.ok('W05 it may become lower, because Telegram restarts its numbers', channel.poll_cursor(:polled) = '20');
SELECT testkit.expect_error($q$SELECT channel.move_poll_cursor('c7000000-0000-0000-0000-000000000002', '1')$q$,
  'W06 a webhook connection has no cursor to move', 'CT403', 'not polled');
SELECT testkit.expect_error($q$SELECT cursor FROM channel.poll_cursors$q$,
  'W07 capture still cannot read the table', '42501', 'permission denied');
RESET SESSION AUTHORIZATION;

UPDATE channel.poll_cursors SET updated_at = now() - interval '6 days' WHERE connection_id = :polled;
UPDATE control.engagements SET mode = 'TERMINATED' WHERE engagement_id = :engagement;
SET SESSION AUTHORIZATION t_cap;
SELECT testkit.ok('W08 a cursor older than six days is not used', channel.poll_cursor(:polled) IS NULL);
SELECT testkit.ok('W09 the thread of an ended engagement had a route', control.thread_had_route(:polled, '1001'));
SELECT testkit.ok('W10 only on its own connection', NOT control.thread_had_route(:webhook, '1001'));
RESET SESSION AUTHORIZATION;

SET SESSION AUTHORIZATION t_api;
SELECT testkit.expect_error($q$SELECT control.thread_had_route(gen_random_uuid(), 'x')$q$,
  'W11 no other process can ask about threads', '42501', 'permission denied');
SELECT testkit.expect_error($q$SELECT channel.move_poll_cursor(gen_random_uuid(), 'x')$q$,
  'W12 or move cursors this way', '42501', 'permission denied');
RESET SESSION AUTHORIZATION;
