-- Ending engagements that nobody approved. Runs after the baseline tests, with testkit and the t_* logins.
\set ON_ERROR_STOP 1
\set QUIET 1
\set lead '\'a8000000-0000-0000-0000-000000000001\''
\set case '\'d8000000-0000-0000-0000-000000000001\''
\set terminated '\'e8000000-0000-0000-0000-000000000001\''
\set withdrawn '\'e8000000-0000-0000-0000-000000000002\''
\set expired '\'e8000000-0000-0000-0000-000000000003\''

INSERT INTO control.tenants (tenant_id, name) VALUES ('18000000-0000-0000-0000-000000000001', 'Unapproved engagements');
INSERT INTO control.users (user_id, tenant_id, email, display_name, password_hash, role)
  VALUES (:lead, '18000000-0000-0000-0000-000000000001', 'lead@t8', 'Lead', 'fake', 'investigator');
INSERT INTO channel.connections (connection_id, tenant_id, provider, label, account_ref, environment, receive_mode)
  VALUES ('c8000000-0000-0000-0000-000000000001', '18000000-0000-0000-0000-000000000001', 'simulated', 'x', 't8', 'simulated', 'fixture');

SET SESSION AUTHORIZATION t_api;
BEGIN; SELECT testkit.ctx(:lead, :case);
SELECT control.create_case(:case, 'T8', 'Unapproved', NULL, 'simulation', NULL);
INSERT INTO control.test_participants (participant_id, case_id, label, consent_ref, consent_at)
  SELECT ('b8000000-0000-0000-0000-00000000000' || n)::uuid, :case, 'P' || n, 'FORM', now() FROM generate_series(1, 3) n;
INSERT INTO control.engagements (engagement_id, tenant_id, case_id, participant_id, connection_id, objective, expires_at, created_by)
  SELECT ('e8000000-0000-0000-0000-00000000000' || n)::uuid, '18000000-0000-0000-0000-000000000001', :case,
         ('b8000000-0000-0000-0000-00000000000' || n)::uuid, 'c8000000-0000-0000-0000-000000000001', 'x',
         CASE n WHEN 3 THEN now() - interval '1 minute' ELSE now() + interval '1 day' END, :lead FROM generate_series(1, 3) n;
SELECT testkit.ok('U01 the lead can terminate an engagement that was never approved',
  (SELECT mode = 'TERMINATED' AND epoch = 2 FROM control.engagement_command(:terminated, 'terminate', 1, 't8-1', sha256('x'))));
SELECT testkit.ok('U02 consent can be withdrawn while an engagement waits for approval',
  control.revoke_consent('b8000000-0000-0000-0000-000000000002', 'x') = 1);
SELECT testkit.ok('U03 that ends the engagement without inventing an approver',
  (SELECT mode = 'TERMINATED' AND approved_by IS NULL FROM control.engagements WHERE engagement_id = :withdrawn));
SELECT testkit.expect_error($q$SELECT control.engagement_command('e8000000-0000-0000-0000-000000000001', 'approve', 2, 't8-2', sha256('x'))$q$,
  'U04 it cannot be approved afterwards', 'CT422', 'not allowed');
COMMIT;
SET SESSION AUTHORIZATION t_worker;
BEGIN; SELECT testkit.ctx(NULL, :case);
SELECT control.expire_engagements();
SELECT testkit.ok('U05 one that was never approved expires', (SELECT mode = 'EXPIRED' FROM control.engagements WHERE engagement_id = :expired));
COMMIT;
RESET SESSION AUTHORIZATION;
SELECT testkit.expect_error($q$UPDATE control.engagements SET mode = 'ACTIVE' WHERE engagement_id = 'e8000000-0000-0000-0000-000000000003'$q$,
  'U06 nothing runs without an approver', '23514', 'engagements_approved_ck');
