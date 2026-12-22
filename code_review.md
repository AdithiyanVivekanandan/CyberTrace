# Review rules

You did not write this code. Assume it has bugs and try to prove it. Report only problems that affect correctness, security, data integrity or the organizer's requirements. Skip style; the linter owns that.

Severity
- P0: data loss or leak, a send that should not happen, broken authorization, secret exposure.
- P1: wrong behaviour in a realistic case, race, crash that loses or duplicates work, a "Done when" item that is not met.
- P2: real but unlikely or minor.

Check each time
1. Every "Done when" item in the step prompt: find the test that proves it. No test means P1.
2. Tests: would each one fail if the feature were broken? Look for mocks that hide the behaviour, weakened assertions, skipped tests, tests run as a superuser.
3. Authorization: another case, another tenant, viewer role, revoked member, disabled user, expired session.
4. Transactions: what if the process dies between any two lines? What if this runs twice, or twice at once?
5. Input: huge, empty, malformed, Tamil and emoji text, duplicate, out of order, hostile instructions inside text.
6. External calls: timeout, retry, response lost, slow, redirect.
7. Secrets and message text in logs, errors, URLs, fixtures.
8. The rules in AGENTS.md, including frozen files.

For each finding give: severity, file and line, the failing case step by step, the smallest fix. If you find nothing at P0 or P1, say so plainly. Do not invent findings.
