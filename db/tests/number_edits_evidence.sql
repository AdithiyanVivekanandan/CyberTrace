-- What capture can read back. Runs after the baseline tests, with testkit and the t_* logins.
\set ON_ERROR_STOP 1
\set QUIET 1

SET SESSION AUTHORIZATION t_capture;
SELECT count(provider_message_ref) >= 0 AS readable FROM capture.events \gset
SELECT testkit.ok('X01 capture can find the events of a message', :'readable');
SELECT testkit.expect_error('SELECT canonical_text FROM capture.events', 'X02 but not their text', '42501', 'permission denied');
SELECT testkit.expect_error('SELECT raw_bytes FROM capture.receipts', 'X03 or the stored bytes', '42501', 'permission denied');
RESET SESSION AUTHORIZATION;
