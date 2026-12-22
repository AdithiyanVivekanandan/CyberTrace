-- Login limits of case_db revision 5. Runs after the baseline tests, with testkit and the t_* logins.
\set ON_ERROR_STOP 1
\set QUIET 1

SET SESSION AUTHORIZATION t_api;
SELECT testkit.ok('A01 ten attempts for one email are allowed',
  (SELECT bool_and(control.begin_login_attempt(sha256('a'), 'address ' || n)) FROM generate_series(1, 10) n));
SELECT testkit.ok('A02 the next one is refused, from any address', NOT control.begin_login_attempt(sha256('a'), 'address 11'));
SELECT testkit.ok('A03 another email is not affected', control.begin_login_attempt(sha256('b'), 'address 1'));
SELECT control.clear_login_attempts(sha256('a'));
SELECT testkit.ok('A04 a correct login starts that email again', control.begin_login_attempt(sha256('a'), 'address 1'));
SELECT testkit.ok('A05 fifty attempts from one address are allowed',
  (SELECT bool_and(control.begin_login_attempt(sha256(n::text::bytea), 'busy')) FROM generate_series(1, 50) n));
SELECT testkit.ok('A06 the next one is refused, for any email', NOT control.begin_login_attempt(sha256('c'), 'busy'));
SELECT testkit.expect_error('SELECT * FROM control.login_attempts', 'A07 the API cannot read the attempts', '42501', 'permission denied');
SELECT testkit.expect_error($q$SELECT control.begin_login_attempt('someone@example.com', 'x')$q$, 'A08 only a digest is stored', '23514', 'login_attempts_email_sha256_check');
RESET SESSION AUTHORIZATION;
UPDATE control.login_attempts SET at = now() - interval '15 minutes';
SET SESSION AUTHORIZATION t_api;
SELECT testkit.ok('A09 the limit ends after fifteen minutes', control.begin_login_attempt(sha256('c'), 'busy'));
RESET SESSION AUTHORIZATION;
SELECT testkit.ok('A10 old attempts are removed', (SELECT count(*) FROM control.login_attempts) = 1);
SET SESSION AUTHORIZATION t_worker;
SELECT testkit.expect_error($q$SELECT control.clear_login_attempts(sha256('c'))$q$, 'A11 services cannot clear attempts', '42501', 'permission denied');
RESET SESSION AUTHORIZATION;
