# Decisions

Newest first. One entry per decision: date, choice, reason, how to reverse it.

- 2026-12-23: Capture reads and moves the poll cursor through two definer functions (`case_0005`). 02 section 5 says capture writes `channel`, but the baseline gave its role no access. It still cannot read any table.
- 2026-12-23: A poll cursor older than six days is ignored. Telegram restarts its update numbers at random after a week without updates, and an old, higher cursor would silently drop new messages.
- 2026-12-23: A thread whose route ended is recorded as `route_revoked`, and one that never had a route as `unrouted_thread`. `control.thread_had_route` tells them apart. A disconnected connection counts as `route_revoked`.
- 2026-12-23: Capture may read `provider_message_ref` (`evidence_0003`), because it numbers the edits of a message. A Telegram edit is a new event of kind `message_edited`, with the revision after the highest one stored.
- 2026-12-23: Only private Telegram chats are in scope. A group holds people who gave no consent.
- 2026-12-23: A verified delivery that cannot be read gets 200 and a `malformed` rejection, because sending the same bytes again cannot help. A database failure gets 503, so the platform sends it again.
- 2026-12-23: Provider secrets are files named `<secret_ref>_token` and `<secret_ref>_webhook` in `CYBERTRACE_SECRETS_DIR`. The database holds only the name.
- 2026-12-23: `check-connection` proves the secret and the account, and sets CONNECTED. It never sets `verified_live_at`; only a round trip does.
- 2026-12-23: The model gateway is one shared process (`python -m cybertrace.gateway`), because workers run as several processes and the limit must hold for all of them.
- 2026-12-23: Low-priority calls gain one priority level for every 30 seconds of waiting. A full queue drops the least urgent waiting call to make room for a reply; the job behind it retries.
- 2026-12-23: An external model needs a simulated case **and** the tenant's permission, as 02 section 7 says. The database rule is looser (either one is enough) and stays as a second barrier.
- 2026-12-23: The caller checks the answer and asks for the one repair (`cybertrace.gateway.client.ask`), so an agent may use its own answer shape and more checks than JSON Schema can express.
- 2026-12-23: **Baseline rule corrected** in `case_0004`. The baseline demanded an approver on every engagement that is not PENDING, so a PENDING one could not end: withdrawing consent and terminating failed with 23514, and one expired PENDING engagement made `control.expire_engagements()` fail for every case. 01 section 11 allows these changes. TERMINATED and EXPIRED no longer need an approver; every running mode still does. To reverse: a new migration with the old rule.
- 2026-12-23: A simulation case uses only simulated connections and a live case never does. A simulation case may use an external model, so a real conversation must not end up in one.
- 2026-12-23: An unknown case and a case of somebody else give the same answer: 404 for reads and 403 `NOT_A_MEMBER` for writes (01 section 14). For writes this follows the general rule, without saying which of the two it is.
- 2026-12-23: Engagement commands store their reply in `control.idempotency_keys` too. The database function answers a repeat with the current state, but the step asks for the first result.
- 2026-12-23: Lists use `limit` (at most 100) and `offset`, and return `items` and `next_offset`.
- 2026-12-23: A `secret_ref` must look like a name (`[a-z][a-z0-9_]*`), so a pasted token is refused and never stored.
- 2026-12-23: Login limits are 10 attempts per email and 50 per address in 15 minutes, in the new table `control.login_attempts` (`case_0003`). The design asked for limits in PostgreSQL but had no table. Someone who knows an email can block its login for 15 minutes; that is the price of the limit.
- 2026-12-23: Sessions end after 30 minutes without use, or 12 hours. The cookie is `__Host-session`, Secure, HttpOnly and SameSite=Strict. Bearer tokens are not accepted.
- 2026-12-23: Every changing request needs an `Origin` header from `CYBERTRACE_ALLOWED_ORIGINS`, also from curl. A missing header is refused.
- 2026-12-23: Services open their transaction through `Caller` and leave it before returning, instead of a FastAPI `yield` dependency. FastAPI may finish such a dependency after the response is sent, which would report a failed commit as success.
- 2026-12-23: Request bodies are limited to 1 MB in our own middleware. FastAPI's built-in limit answers in plain text, not in the one error shape.
- 2026-12-22: The contracts are their own package, `contracts/cybertrace_contracts`, not `cybertrace/contracts/` as drawn in 02 section 3. Teammates can then install it without the backend.
- 2026-12-22: Each agent has an `Exchange` model that holds its request and result. The rules that need both run there, so the backend, the command and the fixtures use the same check.
- 2026-12-22: `error_response` has no `schema_version`, because 01 section 14 fixes its shape.
- 2026-12-23: Extraction results are refused when a value cannot be of its type, such as an email without `@` (01 section 15). The shapes are loose on purpose: a value of the right kind that step 11 cannot normalize is still kept for review. A disguised value is labelled `other`. This replaces the choice of 2026-12-22 to refuse nothing.
- 2026-12-22: A document in a simulated case uses provider `simulated` with kind `document_uploaded`, because provider `upload` cannot be labelled simulated.
- 2026-12-22: Uploaded documents and approved web pages may name a case without a route (`events_routed_ck`, kinds `document_uploaded` and `page_snapshot`). Revision 3 required a route, but these belong to no conversation, so they could not be stored. Messages still need one.
- 2026-12-22: Document findings reuse `intel.observations`. Their source carries `source_kind` and `page`. No separate table.
- 2026-12-22: Sources are requested by a lead or member, approved by the lead only, and revoked by a lead or member. Approval and revocation go through definer functions.
- 2026-12-22: No runtime role can read `control.sessions`. The API uses `create_session`, `resolve_session` and `revoke_session`, and stores only a SHA-256 of the token.
- 2026-12-22: Database errors raised through a pool hold only the type, SQLSTATE and constraint name, because PostgreSQL can quote rejected input. Map errors by SQLSTATE, never by message. See `remove_error_text` in `cybertrace/db/engines.py`.
- 2026-12-22: `ct_relay` exists in both databases, so a role alone does not keep a login in one database. Public connect rights are removed and each login may connect to its own database only.
- 2026-12-22: Database access is async (SQLAlchemy with psycopg), because requests are cancelled and workers send heartbeats while an agent runs. Open case_db transactions only through `cybertrace/db/transactions.py`.
- 2026-12-22: Migrations run as the superuser, as the baseline SQL says, not as owner roles as design 02 says. This keeps the result identical to the tested files.
- 2026-12-22: Settings hold one password per login plus a host and port per database, instead of one URL per role, so each password is stored once.
- 2026-12-22: Timeouts are set on the logins, because settings of a group role do not reach its members.
- 2026-12-22: Logs use an allowlist: `LogEvent` names, UUID objects in `*_id`, digests in `*_sha256`, and a few number fields. Free text cannot be checked for secrets. Third-party log messages are dropped, leaving their source. To allow a new field, extend `cybertrace/core/logging.py`.
- 2026-12-22: PostgreSQL logs omit parameter values and all ordinary errors and warnings, because they can hold message text. The application must record the error type or SQLSTATE instead. To reverse it, edit `command` in `compose.yaml`.
- 2026-12-22: CI runs `make check` with the same throwaway PostgreSQL container as a laptop, not a separate CI service. To reverse it, edit `.github/workflows/check.yml`.
- 2026-12-22: Cross-case matches are shown only to case members and to supervisors.
- 2026-12-22: One login user per process per database, each in exactly one `ct_*` role. This settles a wording difference between the two design documents.
- 2026-12-22: PostgreSQL 16 in Docker Compose, one server with two databases. SQLAlchemy Core, psycopg 3, server-side cookie sessions.
- 2026-12-21: Architecture frozen. Targeted fixes only.
- 2026-12-21: External AI models are off for live cases. Consent revocation ends the participant's engagements. A wider scope needs a new engagement.

Open
- Reuse the existing FastAPI and Qwen code, or start clean. This kit assumes clean.
- Which machine and GPU runs Qwen at the demo. Sets the model gateway limits.
