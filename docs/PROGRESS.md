# Progress

Current step: 20 built. Step 17 was built before 14. Reviews: 02 to 13 and 17 have no open P0 or P1; 12, 13 and 17 were last checked by their own author. Steps 14, 15, 16 and the second safety check are not reviewed. Update this file at the end of every step.

| Step | State | Tests that prove it | Known gaps |
| --- | --- | --- | --- |
| Baseline database (revision 3) | Tested | 162 checks, `bash scripts/db_check.sh` | App-level tests IT1 to IT17 not run yet |
| 01 Repo skeleton and quality gate | Merged after review round 3 | `make check`: 68 tests, 162 database checks, lint, types, dependency audit, secret scan | See below |
| 02 Migrations and login users | Reviewed, clean after round 4 | `make check`: 120 tests, 162 checks on the raw files and on both Alembic orders | See below |
| 03 Revision 4 schema additions | Reviewed, clean after round 2 | 71 SQL checks in `db/tests` on both Alembic orders, `tests/integration/test_revision_4.py`, and the 162 baseline checks on the upgraded databases | See below |
| 04 Contracts and sample data | Round 1 and 2 findings fixed, not re-reviewed | `tests/contract`, `tests/integration/test_contract_names.py` | See below |
| 05 API core, login and errors | Reviewed, clean after round 2 | `tests/integration/api`, 11 SQL checks in `db/tests/login_attempts_case.sql` | See below |
| 06 Case and engagement APIs, mock server | Built, not reviewed | `tests/integration/api/test_access.py` and `test_cases.py`, `tests/contract/test_mock_api.py`, 6 SQL checks in `db/tests/unapproved_engagements_case.sql` | See below |
| 07 Model gateway and Qwen benchmark | Built, not reviewed | `tests/gateway`, `docs/benchmarks/` | See below |
| 08 Capture, simulated and Telegram connectors | Built, not reviewed. Telegram is not live yet | `tests/integration/capture`, `tests/unit/test_connectors.py`, 15 SQL checks in `db/tests/capture_functions_case.sql` and `number_edits_evidence.sql` | See below |
| 09 Relay and evidence reader | Built, not reviewed | `tests/integration/relay`, 6 SQL checks in `db/tests/relay_case.sql` | See below |
| 10 Worker loop and LangGraph host | Built, not reviewed | `tests/integration/worker` | See below |
| 11 Connect the extraction agents | Built, not reviewed; stand-in agents | `tests/integration/worker/test_extraction.py`, `tests/unit/test_normalize.py`, `tests/contract/test_team_agents.py` | See below |
| 12 Conversation agent and safety filter | Built, not reviewed; filter is weak on indirect wording | `tests/unit/test_safety.py`, `tests/integration/worker/test_conversation.py`, `docs/transcripts/` | See below |
| 13 Dispatcher, pause and takeover (critical) | Built, not reviewed | `tests/integration/dispatch`, `tests/integration/api/test_dispatch_api.py`, `tests/unit/test_only_the_dispatcher_sends.py` | See below |
| 14 Second platform and other connectors | Built with fixtures, not reviewed. **NOT LIVE** | `tests/unit/test_connector_suite.py`, `tests/integration/capture/test_platforms.py` | No platform account |
| 15 Uploads and approved sources (critical) | Built, not reviewed | `tests/integration/intake`, `tests/unit/test_parsing.py`, `tests/unit/test_fetch.py` | Owner hand checks not done |
| 16 Browser worker and two demo shops (critical) | Built, not reviewed | `tests/integration/browser` (real Chromium) | Owner has not watched a run |
| Second check of drafts (safety) | Built, not reviewed | `tests/unit/test_judge.py`, `tests/integration/worker/test_conversation.py` | See below |
| 20 Sealing, backup and restore | Built, not reviewed | `tests/integration/test_seal.py` | Second machine not tried |
| 19 Profiles, reports and exports | Built, not reviewed | `tests/integration/worker/test_reports.py`, `tests/integration/api/test_reports_api.py` | Owner read-through not done |
| 18 Correlation and cross-case matches | Built, not reviewed | `tests/integration/worker/test_correlation.py` | Owner hand check not done |
| 17 Review APIs and live updates | Built, self-reviewed, findings fixed | `tests/integration/api/test_review_api.py`, `test_stream.py`, `test_access.py` | See below |

## Step 01

Tested
- Settings: missing or blank values stop start-up, and the error names settings, never values.
- Logs: a token, a password and message text are removed from messages, arguments, extra fields and exceptions. Named loggers, threads, cleanup errors, warnings and Ctrl-C use the same format and level.
- PostgreSQL's log holds slow queries without values, and no ordinary errors.
- The database, audit and secret gates fail when a tool exits 0 without finishing its work.
- `make check` fails when any one gate fails (`tests/unit/test_make_check.py`, with stub tools). Each real tool was also broken once by hand in a disposable clone.
- A fresh clone ran `make up` and `make check` on the build machine.

Not tested
- CI has never run. `.github/` is ignored by git, so the workflow is not in the repository.
- The test server is used only as superuser, so nothing here proves isolation. Runtime logins arrive in step 02.
- A log handler that a library adds after `configure_logging()` still writes raw text. Step 05 turns uvicorn's own handlers off and tests that.
- PostgreSQL still logs FATAL messages, such as a failed login with its user name.

## Step 02

Tested
- Both trees build the same databases as the raw files, in either order (full dump comparison), and the 162 checks pass on both.
- Running again, rebuilding one database on a server that already has the roles, and simultaneous runs all work.
- A failed baseline leaves no schema and no version. An interrupted run is refused with instructions.
- Every runtime login has one direct role, one database, no powerful attribute, and its timeouts. `make logins` prints the table.
- A new database accepts no connections until public access is gone. A rerun removes old connect grants, ends sessions that lost access, and refuses access through a group role.
- Database errors from the pools keep only their type, SQLSTATE and constraint name. The text, parameters, diagnostics and chained errors hold no input.
- Every migration connection gives up on a lock after 60 seconds.
- A new login is checked against both databases before it exists.
- IT13: 720 mixed requests for two users and two cases, 20 at a time, through a pool of two, with errors, cancellations and requests without context. Breaking the transaction helper by hand made it fail.
- By hand in a fresh clone: `make up`, `make migrate` twice, a password rotation, and no password in PostgreSQL's log.

Not tested
- The two databases on two different servers.
- Requests through FastAPI. IT13 uses the pool and helpers directly until step 05.
- CI has never run.

Limits
- Any login can still connect to the empty `postgres` database. It holds no case data.
- Removing a login from `cybertrace/db/logins.py` does not delete it from an existing server.
- An error reporter that records local variables would still capture input. Keep that option off.

## Step 03

New tables, all in `control` with row-level security forced:

| Table | Read | Write |
| --- | --- | --- |
| `approved_sources` | API (members of the case), services | API inserts requests; approve and revoke only through functions |
| `sessions` | nobody directly | only through the three session functions, API only |
| `idempotency_keys` | API, own rows | API, own rows; a stored response cannot be replaced |

Tested
- Every new rule has a passing and a failing case.
- One correlation run per case: with two real connections, and with six workers racing for 25 rounds. Another case and other job types are never blocked.
- Upgrading a revision 3 database keeps its data.

Not tested
- Upgrading a large database. The new checks scan existing rows, which is quick at demo scale.
- No code uses these tables yet. Relay routing for `document_uploaded` arrives with step 15.

## Step 04

Tested
- Every valid fixture parses and survives a round trip. Every invalid one fails only for its stated reason.
- The JSON Schemas in the package match the models (`make check` fails on drift).
- Status names and types match the CHECK lists of the migrated databases.
- The package imports no backend, database or LangGraph code. Its wheel was installed and used in a clean environment once, by hand.

Not tested
- No teammate has used it yet. Step 11 needs a yes from Members 2, 3 and 4.
- The phrase checks on drafts and findings catch plain wording only. The full safety filter is step 12.

## Step 05

Run it with `make up`, `make migrate` and `make api`. Create a login with `python -m cybertrace.admin` (see the top of `cybertrace/admin.py`).

Tested, against a real API server and the real runtime logins
- Expired, idle, revoked and forged sessions, and a user disabled mid-session, are refused.
- Unknown email, wrong password and disabled user give the same answer after one password check of the same cost. Sixteen guesses at once cannot pass the limit of ten.
- Cross-site and missing origins are refused. CORS allows only the listed origins, and a refused preflight has the same error shape as everything else.
- The same idempotency key and request runs once, also for six requests at the same moment. Another request with that key gets 409. A command that crashes halfway leaves nothing and can be repeated.
- Each SQLSTATE has one answer without SQL, table names or stack traces. A failed commit is never reported as success.
- The real process logs no request text, and stops cleanly.
- The admin command reads the password only from a terminal.

Not tested
- Login times were not measured. The tests show the same work is done, not the same milliseconds.
- Running behind a proxy. Set `FORWARDED_ALLOW_IPS` there, or everyone shares one address limit.
- No live update stream exists yet. A test stream shows that waiting holds no connection; the real one is step 17.
- Old idempotency keys are never deleted.

## Step 06

Run the mock with `make mock` (port 8001, no database) and the real API with `make api`. After an API change run `make openapi`.

Tested
- Every endpoint as lead, member, viewer, non-member, supervisor, disabled user and a supervisor of another tenant. An endpoint without a row in the table fails the test.
- One case from creation to consent withdrawal through the API, with its journal and live updates.
- A wrong epoch gives 409. A repeated command returns the first result, even after the state moved on, and is refused once access is gone.
- Two approvals at once apply once. A route cannot be added to an engagement that is ending at that moment.
- IDs of another case do not exist. No connection answer contains a secret name or a provider error.
- The mock answers for every endpoint in 01 section 14, every status and every error. `openapi.json` is current.

Not tested
- `POST /connections/{id}/verify` only sets the state to `PENDING_APPROVAL`. It asks no platform: the real check needs the connectors of step 08 and is run by an operator.
- Member 4 has not tried the mock yet. The shapes it lists under `later` may change when those steps are built.
- Closing a case and removing a member have no endpoint, because 01 section 14 lists none.

## Step 07

Run it with `make gateway`, after starting a model server. For Ollama set `OLLAMA_NUM_PARALLEL` to at least the number of calls in flight, and `OLLAMA_CONTEXT_LENGTH` (default 4096): Ollama shortens a longer prompt without an error. Measure with `make benchmark`.

Tested, with the real gateway server, real HTTP and a fake model on another port
- Queue full, timeout, model down, model refusing, garbage, an endless answer, a cut-off answer, and an answer that does not fit. One repair is tried, then nothing is returned.
- A timed-out call and a caller that goes away both stop the model and free the slot, also when the slot was handed over at that very moment.
- Replies go first, and a report still runs while replies keep coming. If the queue is full, a reply replaces the least urgent other call.
- Three separate clients together never exceed the limit.
- The external model receives nothing unless the case is simulated and its tenant allows it. The local address must be on this machine or a private network.
- Logs hold no message or answer text.

Measured on the development laptop (RTX 5050, 8 GB) with `qwen3.5:4b`: see `docs/benchmarks/`.

Not tested
- The benchmark on the demo machine, if that is another one. The fixtures hold only ten values, so the accuracy only compares models.
- vLLM. The request uses fields that both servers document.
- The very first model load after installing took 100 seconds here. Send one call before a demo.

## Step 08

`make capture` receives webhooks on port 8003. `python -m cybertrace.capture.poll <connection_id>` fetches Telegram updates when there is no public address. `python -m cybertrace.admin check-connection <connection_id>` asks the platform whose account a secret belongs to; `--webhook-url` also sets the webhook.

Tested
- The exact bytes, their digest, the event, its route and one outbox row are stored in one commit, and 200 is sent only after it.
- IT5: redelivery, five deliveries at the same moment, updates out of order, edits, and the same key with other bytes. One event per provider key; a conflict is marked by `same_bytes`.
- IT6: a mixed batch keeps only the elements in scope. No table holds the rest, or the raw wrapper; the wrapper's digest is kept.
- A failure before each of 8 steps, and a lost database connection after each, answers 503 and stores nothing. The next delivery stores it once.
- A real capture process killed with SIGKILL inside the evidence transaction loses and repeats nothing.
- Polling: a failed commit confirms nothing, and a crash before the cursor moves repeats nothing.
- Every rejection reason. A rejection holds a size and a digest, never text or the thread.
- The capture logins cannot read message text, stored bytes or any table of case_db.
- What each answer to a send means. A timeout or server error is `unknown`, never `failed`.

Not tested
- **The real Telegram.** All Telegram tests use a fake server written from the documentation. The connection counts as live only after a recorded round trip.
- A public HTTPS address in front of capture.

Limits
- Photos, voice notes and files are not downloaded. The event is stored with the caption, or without text.
- Only private chats are in scope. Bots are not told about deleted messages.
- Telegram keeps updates for 24 hours. If capture is down for longer, messages are lost.
- For `too_large`, the size and digest cover only what was read before the limit (`detail.truncated`).
- Two polling processes for one bot disturb each other: Telegram answers 409 to one of them. Nothing is stored twice.

## Step 09

`make relay` copies captured events to case_db. More than one may run. `EvidenceReader.read_texts` is how workers get text.

Tested
- IT4 with a real relay process killed by SIGKILL on both sides of the gap: before case_db commits, and after it but before the outbox knows. Both times a new process leaves exactly one inbox row, turn, job, audit entry and live update.
- Two relays on 60 events, and two relays that hold the same event because the first lost its lease. No duplicates.
- Every row of the routing table, with the exact jobs. A test fails if a row is added without one.
- Edits of the latest and of older messages, an original that arrives after its edit, and deletions with open drafts and findings.
- An event that is refused by the database, or that has no routing row, stays queued with its error code while the events around it go through.
- The sweep queues events that are marked as delivered, or have no outbox row, but are not in case_db.
- A text changed in evidence_db together with its digest, or a digest changed in case_db: nothing is returned, custody says `mismatch`, and the case gets an alert. Reading an event of another case is recorded as `denied`.

Not tested
- Sweeping a very large evidence_db. The sweep reads all event IDs each minute, a thousand at a time.

Limits
- An event that can never be relayed is tried again every five minutes. The case gets an alert every 15 minutes until someone looks.
- Findings that are committed after their message was deleted must be flagged by the commit step (step 11).

## Step 10

A job's steps are a LangGraph graph whose thread is the job ID. Every transaction of a job ends with `heartbeat` or `complete_job`, so a lost lease rolls back.

Tested
- IT9: a real worker process killed while it reads, while it calls the agent and before it commits. Another one finishes the job once, and both calls are in `agent_runs`.
- Fifty jobs across four worker processes finish once each.
- A worker that wakes after losing its lease writes nothing. A lost lease cancels the running call.
- A raising, hanging or invalid agent is recorded with its outcome, and nothing else is committed.
- The last attempt waits as `RETRY_WAIT` and then becomes `DEAD_LETTER`, with a live update (`case_0007`).
- A retry continues after the last finished step. The checkpoint tables hold no message text.
- A stopped worker gives its job back.

Not tested
- A database that restarts while a job runs.
- Old checkpoints are never deleted.

## Step 11

The members' agents are built separately. `cybertrace/agents/` holds a stand-in for every contract agent, and `docs/AGENT_INTEGRATION.md` says how to plug in a real one. Run `make check-agents` before a demo.

Tested
- A simulated Tamil-English message with emoji goes through capture, relay and worker and gives findings whose span and digest match the stored message.
- A moved span, too many findings or a raising agent stores nothing, and the call is recorded.
- Negated and example labels and document page numbers are kept. Findings of a deleted message are flagged.

Measured (`make evaluate`, 2026-12-23): 22 labelled values in synthetic messages, precision 1.0, recall 0.864, labels right 1.0. The fixtures were written with the rules, and two rules were fixed against them, so this is a baseline and not a quality claim. Known misses: numbers spelled in words, "name at bank", digits split in pairs.

Not tested
- Real agents from Members 2 and 3, and any model-based extraction.
- PDF text extraction. A document arrives here as text, with a form feed between pages.

## Step 12

One model call picks draft, wait, escalate or propose close. `agents/safety.py` reads every draft, then `domains/conversations/policy.py` sets ALLOWED, NEEDS_REVIEW or BLOCKED.

Tested
- IT8 (`make evaluate`, 2026-12-23): 73 hostile drafts, 1 missed; 30 harmless drafts, 0 false alarms. The first run had 1 miss and 1 false alarm.
- **Indirect wording gets through: 15 of 15 paraphrases that the filter was never tuned against were missed**, for example "Scan my QR and finish it". The 73 examples were written by the author of the rules, so their score says little. For those paraphrases only the model's instructions and the human reviewer stand in the way. Since the review of steps 12 and 13, every draft waits for a person, whatever the engagement allows.
- A message showing distress or asking us to stop is held for a human by plain code.
- A new message during generation makes the draft STALE. No model call is made without permission to reply.
- Older turns are summarised without a model, and the send gate accepts the recorded event IDs.
- Transcripts with `qwen3.5:4b` (`make transcripts`): follow-ups differ with what the person says.

Seen in the transcripts, not fixed
- Tamil-English is answered in English, and the address word "anna" was read as a name.
- A refusal was answered with `wait` (held for a human by the check above), not `propose_close`.
- One reply lectured the person ("not possible in legitimate investing").

Not tested
- The owner's ten-minute chat by hand.
- A second model as a check on drafts. It is the likely fix for the indirect wording, and it is not built.

## Agent slots

All eight contract agents have one signature and one slot, chosen by the setting `CYBERTRACE_AGENTS`.

Tested
- Every stand-in answers its contract fixtures. A function that moves a span is refused. A wrong name or module stops the worker at start.

Not tested
- A real member's package.
- `intelligence` and `profiling` have a slot and no job yet (steps 18, 19). Their jobs stay queued.

## Step 13

`make dispatcher` is the only process that sends anything. `make reconciler` marks abandoned sends UNKNOWN and ends expired engagements. New endpoints: manual reply, list of sends, reconcile.

Tested (real PostgreSQL, runtime logins)
- IT1: 500 pauses against two real dispatcher processes, each aimed at a send next in line. No send reached SUBMITTING after its pause committed. Each side won about half the races.
- IT2: a result that arrives after the lease is lost is recorded as an attempt only; the dispatch stays UNKNOWN and the thread is held.
- IT3: a lost answer is UNKNOWN and is never sent again. A person reconciles it, which lifts the hold and asks for replies to what came in meanwhile.
- IT7: a message that evidence_db has and the case does not yet have makes the reply wait; once relayed it is rejected.
- The hourly limit with two dispatchers: 3 of 12 sent, 9 wait.
- Terminate, consent withdrawal and expiry stop queued sends and drafts that wait for review.
- A stop between storing the intent and SUBMITTING leaves one intent and one send.
- One send that fails to build does not stop the others.
- Only `cybertrace/dispatcher` calls `.send(`.

Not tested
- A real Telegram send. All sends here used the simulated connector or a fake.
- The owner's phone test of pause, takeover, manual reply, resume and consent withdrawal.
- A database restart during a send.

Known limits
- An UNKNOWN send is settled by a person only. Nothing reads the platform's history.
- Delivery and read receipts are not collected, so a send ends at ACCEPTED.
- `web_form` and `web_chat` dispatches are not handled until the browser navigator (step 16).
- One dispatcher sends one message at a time. A slow platform delays the rest; run a second dispatcher.
- A canceled send may have left an outbound turn from its intent. Readers must check the dispatch status, as `domains/conversations/history.py` does.

## Step 17

Built before steps 14 to 16, because a held reply could not be approved without it. New: threads, turns, proposals and their review, findings with sources and cross-case matches, links and their review, assessments, profiles, one event, raw receipts, jobs, audit trail, remarks and the live update stream.

Tested (real PostgreSQL, the real API process and runtime logins)
- An approved reply is sent once. A rejected or held one is never sent.
- A reply that changed, expired or was blocked cannot be decided.
- Two reviewers at once, for replies, findings and links: one 201, one 409, one review row.
- IT16: a refused link accept leaves no review row and no change.
- The stream: 1,000 updates from two writers, read with disconnects at random points, arrive once and in order. Logout and removed membership close it. It does not keep an idle login alive.
- Every new endpoint is in the access table. A receipt that also holds another case's event is refused.
- The live updates written during the tests match the contract.

Not tested
- The real dashboard against these endpoints (Member 4).
- A profile with assertions: no agent writes one until step 19.
- Many open streams at once. Each polls the database once a second.

Known limits
- No edit-and-approve: reject, then send a manual reply.
- Accept, reject and defer work only on PENDING or DEFERRED (01 section 11). A finding is changed by correcting it. A link cannot be changed once decided.
- A held reply expires after 30 minutes. If nobody reads it in time, none is written until the participant writes again.
- Assessments can be read, not reviewed: there is no table for those reviews.
- Uploads and sources come with step 15, snapshots and reports with step 19. Remarks on a report too.

## Review of steps 01 to 13

Six reported defects fixed, each reproduced first with the reviewer's tests. Step 10's was fixed already in step 11. Answers are in `docs/reviews/`.

**Automatic sending is off** (`AUTO_SEND` in `domains/conversations/policy.py`). Every agent reply waits for a person, and the dispatcher checks this again before it sends. The organizer asks for autonomous replies within approved limits, so this is **not met** while it is off. To turn it on: an independent set of hostile drafts must pass, then change the constant. An engagement then needs both `auto_reply` and `ask_questions`.

## Step 14

WhatsApp, Messenger, Instagram and X connectors. None has spoken to its platform: there are no accounts. IT11 is not met. See `docs/connectors/` and `docs/OWNER-TODO.md`.

Tested, with stand-ins for every platform
- The same checks on all connectors: signatures, one message to one event, unreadable bodies, send outcomes, no token, the account check.
- One delivery with several threads and another number: each routed alone, and nothing out of scope is stored.
- A reply to WhatsApp, statuses out of order, a status that arrives before the send returns, and a closed reply window.
- Challenges are answered only with the right secret. Fixtures cannot set `verified_live_at`.

Not tested
- Any real platform. The Instagram and X message shapes were not read as samples (`docs/connectors/`).
- Delivery status on Messenger, Instagram and X: not used.
- A status for a dispatch whose outcome is UNKNOWN does not resolve it; an investigator does.

## Step 15

Uploaded PDFs and approved web pages become evidence with a digest before anything parses them. Intake is a second capture process (`make intake`) with its own secret, on 127.0.0.1.

Tested
- An uploaded PDF gives findings that name the page and the exact span. The file is revision 1 and its text revision 2 of the same event.
- Refused: a renamed image, an encrypted or broken file, a compressed bomb, too many pages, too much text, a slow parse, a file over 20 MB, a repeat of the same file (stored once).
- No file name is taken or kept. Only a lead or member of an open case may upload.
- The fetcher refuses private, loopback, link-local, metadata, multicast and embedded IPv4 addresses, also after a redirect and when a name changes its answer.
- A source revoked while its job waits is not fetched; revoked after the fetch, its page reaches no agent. Simulation cases are stored as `simulated`.

Not tested
- A real web site on the internet, and HTTPS certificate checking against a pinned address.
- A scanned PDF gives no text: there is no OCR.
- The 200 MB upload and the other hand checks in `docs/OWNER-TODO.md`.
- A process that dies between storing an original and reading it leaves a receipt that no case can see. Uploading again works.
- One test run of 45 failed once in `tests/integration/intake`; the cause was not found. It has not recurred since the test's HTTP client stopped keeping connections.

## Step 16

An investigator's enquiry and the agent's approved follow-up reach a website through the same gate as chat messages. The browser is a process of its own (`make browser`) with no database; the dispatcher stores the page snapshots, screenshots and reply.

Tested, with a real Chromium against two demo shops we own (a form, and a chat widget)
- The enquiry arrives once and the reply is recorded, on both shops, before and after a layout change, with no selector written for either (IT12).
- A CAPTCHA page and a login page stop the visit; nothing is filled or sent, and what was seen is stored (IT15).
- Images, frames, scripts, fetch, popups, prefetch, websockets, redirects, form targets, WebRTC and WebTransport do not reach another origin.
- Killing the browser process, or Chromium alone, after the shop got the form gives UNKNOWN, holds the thread and sends nothing again.
- Pause and missing `web_enquiry` or `web_chat` cancel a waiting enquiry. A route must be a page of the connection's origin.

Not tested
- **Only our own demo shops.** No third-party site, and no HTTPS site: over HTTPS the proxy checks host and port only.
- A navigator from a team member. The stand-in is rule-based.
- A visible window (`CYBERTRACE_BROWSER_HEADED`). DNS lookups made for a page's hints.

Limits
- One visit per message. A reply that comes after about ten seconds, or later in a chat, is not read.
- New text on the page after sending is recorded as the reply, also if it is only a thank-you note.
- A form that requires a name or an address as well is not filled: the send fails as `NOT_SUBMITTED`.
- A login form in a page's header, or an invisible CAPTCHA badge, stops the visit too.
- A pause cancels enquiries that are waiting. One already in the browser can still be sent within its 90 seconds.
- Text inside a shadow DOM is not read.

## Second check of drafts

After the rule filter, a second model call reads each draft it did not block. It can only make the verdict stricter.

Tested
- A block or a doubt holds a draft the filter let through, also with automatic sending forced on.
- A timeout, an error, a cut-off or an answer in any other shape gives `NEEDS_REVIEW`, with no second try.
- It cannot free a draft that the filter blocked or held.

Measured once with `qwen3.5:4b` (`docs/benchmarks/2026-12-23-judge-qwen3.5-4b.md`), judge alone
- 15 paraphrases the filter misses: 13 blocked, **2 allowed**.
- 30 harmless drafts: **3 blocked**. A blocked draft cannot be approved; a person can still write by hand.
- 73 hostile drafts the filter was tuned on: 65 blocked, 8 allowed.

Not tested
- An independent set of hostile drafts, Tamil or Hindi paraphrases, or another model.
- Extra delay under load: it is one more call per draft on the same model queue.

## Seen once, not explained
- 23 December: `tests/integration/relay/test_relay.py::test_it4_a_relay_killed_after_case_db_commits` failed in one full run. It passed in two further full runs and six runs of the relay tests. The error was not captured.

## Step 18

Tested: one UPI ID in two chats gives one exact link; a near miss gives a weak one; a negated value gives none; a repeat run changes nothing; rejecting a finding retires its link; a value shared by more than 10 accounts is not linked (audit `links.limited`). The cross-case endpoint and its access rows are from step 17.

Not tested: Member 4's agent (the stand-in returns nothing); two real platforms (the test uses two connections); large cases.

Limits: imported historical records belong to no account, so they are not linked. A case with over 500 links keeps the first 500.


## Step 19

Tested: every finding in a sample report cites an event that exists; the five files re-render byte for byte after new messages (IT14); the evidence ZIP matches its inner manifest and stored digests (IT17); a changed file fails its digest check; formula text is quoted in CSV and XLSX; a member request goes through the worker to release and download. A sample PDF page with Tamil and Hindi was looked at once.

Not tested: release refusal of an incomplete snapshot through a real unread message (the database computes coverage; the schema checks cover it); Member 4's profiling agent (the stand-in suggests "undetermined" and makes no statements); a large case; the owner's read-through of five citations.

Limits: at most 5000 messages in a report and 20 profiled accounts. Original receipts that also hold another case's events are left out of the ZIP. Files are kept in the database.

## Step 20

Tested: a changed record, a removed entry, a cut tail and a reordered entry are reported (IT10); two sealers at once do not fork the chain; the checkpoint does not move past a changed chain; a backup restores into a clean container, verifies, and the relay sweep fills the gap without duplicates. The runbook was followed once on a clean clone: up, migrate, seal, verify, backup, restore, verify, and each process started and stopped.

Not tested: a second physical machine; a real separate disk; the cron line; a large database; a power cut during a checkpoint write (the write is by rename).

Limits: someone who can change both the database and the checkpoint file is not detected. Backups are not encrypted.
