# CyberTrace backend and database design


Dec 21, 2026 · @BUVANESH S

## 1. Status and how to read this

This is the single reference for the CyberTrace AI backend and databases (TN Police Hackathon 2026, problem statement 3). It merges the approved architecture, the database revision 3 schema and the results of the validation pass. The agents and the frontend are built by other team members; this document defines what the backend gives them and expects from them.

| Item | State |
| --- | --- |
| Architecture | Approved and frozen at the component level (21 Dec 2026). Changes only for a requirement, a reproducible failure, a security issue or a data-integrity problem. |
| Database schema | Revision 3, files in `/mnt/project-files/backend/db/` |
| Schema tests | 162 checks, 0 failed, fresh PostgreSQL 16.15, including real logins, restart and dump/restore |
| App integration tests | Not run yet (17 listed in section 18) |
| Decision 1 | **Cross-case matching: APPROVED (22 Dec 2026), scoped to members and supervisors.** Built and tested behind a database function; the API endpoint ships in week 4 (section 21). |

How to read the guarantees. **Schema-tested** means the database itself refuses the wrong action and a test proves it. **Designed** means a component is specified but not yet built or tested end to end. **App-enforced** means a named service owns the rule and an integration test will cover it. Nothing app-level is called verified until its integration test passes.

Key dates: abstract due 27 Dec 2026 (to be confirmed with organizers), event 29 Jan 2027.

## 2. Requirements and scope

The organizer’s problem statement is the authoritative requirements document. The backend owner is responsible for everything except the agents and the frontend: connectors, both databases, relay and jobs, LangGraph hosting, output validation, policy and dispatch, reports and exports, operations, tests and submission documents.

| PDF area | What the backend must make possible | Where in this design |
| --- | --- | --- |
| B(a), B(n), E.1 | Connected accounts on real platforms through permitted APIs; receive, send, identify platform and thread, keep separate histories, report failures and restrictions; common connector interface | Sections 4, 8, 10, 15 |
| B(b) | Controlled browser for authorized e-commerce test sites; stop on CAPTCHA or unsupported login | Sections 4, 10 |
| B(c), B(j) | Case creation with references and leads; approval before engagement; limits; takeover, pause, terminate; corrections; link approval; audit | Sections 5, 10, 11 |
| B(d), B(e) | Autonomous conversation inside approved boundaries by four coordinated agents | Sections 9, 15 |
| B(f) | Extracted identifiers tied to the original message; observed vs claimed vs inferred | Section 12 |
| B(g) | Cross-platform and cross-case correlation; exact vs weak; never identity from a shared indicator | Section 12, Decision 1 (approved) |
| B(i) | Dashboard data including related accounts and cross-case matches | Sections 14, 15 |
| B(k), B(l), B(m) | Evidence-linked profiles; preserved records with SHA-256 of exports; reports in PDF, CSV, XLSX | Sections 6, 13 |
| C | Consolidated output records | Sections 7, 13 |
| D.1–D.10 | Simulated never shown as live; authorized accounts and consenting participants only; no bypass, no OTP or payments; originals separate from AI output; access control and limits on third-party AI; unavailable integrations clearly reported | Sections 5, 6, 12, 20 |
| F | Nine submission items | Section 19 |

The full row-by-row traceability with test IDs is in the [validation report](https://claude.ai/artifact/LKS1BX7QGKoydQVm8mru1G).

## 3. Design principles

1. **One modular monolith, separate processes.** A single Python (FastAPI) codebase runs as api, capture, relay, worker, dispatcher, seal and reconciler processes, plus a Playwright browser worker. Each connects with its own database role. No Redis, Celery, Kafka, Neo4j, vector database, Kubernetes or microservices, because no requirement or measured bottleneck calls for them.
2. **Two PostgreSQL 16 databases.** `evidence_db` (A) answers “what did our connectors receive or submit” and is append-only. `case_db` (B) holds permissions, processing, interpretations, decisions and reports, and is primary data in its own right.
3. **Routing comes from our records, never from the payload.** A route maps (connection, provider thread) to exactly one active case and engagement. Unknown threads get no AI job and no reply.
4. **Capture first, acknowledge after commit.** Raw bytes, digests, events and an outbox row are written in one A transaction before the provider gets its 200. No model call sits on the inbound path.
5. **Postgres is the queue.** Jobs are claimed with SKIP LOCKED, leased, and fenced at commit; a worker that lost its lease cannot commit results.
6. **Idempotency by unique keys.** Provider event keys for webhooks; natural unique keys for inbox rows, extractions, dispatches, reviews and exports; `Idempotency-Key` only for investigator API commands.
7. **Only the dispatcher sends**, for chats and websites alike, through one send gate held under the engagement lock. No blind retry of an unknown outcome.
8. **Agents are pure functions.** Typed request in, typed JSON out, no database handle, no credentials, no network except the model gateway. Every output is validated before it is stored.
9. **One canonical comparison basis.** Staleness and snapshots use explicit sets of evidence event IDs, never sequence numbers or turn IDs.
10. **Least privilege in the database.** Row-level security on every case table; anything that must work before a case is known goes through a narrow, audited database function.
11. **Fixtures first, live in parallel.** A clearly labelled simulated connector unblocks all teams; live integrations count only after a recorded round trip.
12. **Honest protection level.** Append-only grants and triggers, SHA-256 everywhere, a hash-chained manifest checked against a checkpoint kept off the database host, and tested restores. No claim of forensic certification.

## 4. Runtime architecture

[Figure 1. Each process holds only its own database role; only the dispatcher sends (runtime architecture · processes, data stores and what each one does)](https://claude.ai/artifact/D7EX5wscn6ji87UkHVWs26)

*Mermaid source, figure 1:*

```mermaid
flowchart TB
  subgraph EXT[Outside the system]
    P[Messaging providers<br/>Telegram, WhatsApp, Messenger,<br/>Instagram, X]
    UI[Investigator UI<br/>REST + SSE, frontend team]
    WEB[Authorized test websites<br/>two e-commerce sites]
  end
  subgraph PROC[Processes: one FastAPI codebase, one DB role each]
    CAP[Capture<br/>verify webhook, resolve_route]
    API[API<br/>sets app.user_id, app.case_id]
    DSP[Dispatcher<br/>only sender: gate + lease]
    REL[Relay<br/>outbox A to inbox B]
    WRK[Worker + agents<br/>claim_job / complete_job]
    BRW[Browser worker<br/>Playwright]
    SEAL[Seal worker<br/>hash-chains A]
    REC[Reconciler<br/>reaper, expiry]
    MG[Model gateway<br/>external only if tenant allows]
  end
  subgraph DATA[Data]
    A[(evidence_db A<br/>append-only originals<br/>manifest, custody)]
    B[(case_db B<br/>cases, jobs, chats, intel,<br/>reports; RLS everywhere)]
    CK[/Checkpoint file<br/>off the DB host/]
  end
  P -- webhook / poll --> CAP
  CAP --> A
  CAP -. route lookup .-> B
  A -- outbox --> REL --> B
  B --> WRK
  WRK -- evidence reader --> A
  WRK --> MG
  UI <--> API <--> B
  API -- case-checked download --> A
  B --> DSP
  DSP -- send --> P
  DSP --> BRW --> WEB
  DSP -- outbound intent/result --> A
  SEAL --> A
  SEAL --> CK
  REC --> B
```


One codebase runs as separate processes so that a bug in one cannot reach data it was never granted. The dispatcher is the single way out to a provider or website. The evidence reader (used by the worker and the API) is the single way original content reaches agents or the UI, and every read is written to the custody log.

| Process | Database roles | Reads | Writes | Must never |
| --- | --- | --- | --- | --- |
| Capture | `ct_capture` (A), `ct_capture_lookup` (B) | `resolve_route()`, `resolve_connection()` | receipts, events, receipt\_events, artifacts, rejections, outbox (A) | read case data; call a model |
| Relay | `ct_relay` (A, B) | event references in A (no text) | inbox, turns, threads, jobs (B); outbox state (A) | read message text |
| Worker | `ct_worker` (B), `ct_evidence_reader` (A) | case data in its job’s case; canonical text via evidence reader | agent\_runs, extractions, observations, links, proposals, snapshots | send anything; change authorization |
| Dispatcher | `ct_dispatcher` (B), `ct_capture` (A) | engagement state through the gate | dispatches, attempts, delivery events (B); outbound intent and result (A) | change engagement mode, scope or approvals |
| API | `ct_api` (B), `ct_evidence_download` (A) | case data for members only | investigator actions; commands through definer functions | read password hashes; write memberships or engagement mode directly |
| Seal worker | `ct_seal` (A) | digests and metadata | manifest, custody | change originals |
| Reconciler | `ct_worker` (B) | expired leases and engagements | reaper and expiry functions | send anything |
| Browser worker | none | instructions from the dispatcher | page snapshots through capture | submit anything the dispatcher did not authorize |

## 5. Roles, trust boundaries and access control

**Identity.** The API authenticates the investigator, then starts every transaction with `set_config('app.user_id', $1, true)` and `set_config('app.case_id', $2, true)`. Both are transaction-local, so a pooled connection cannot carry them into the next request. Services set only `app.case_id`, per job. The database trusts the API for the user id; that is the one trust boundary it cannot check.

**Row-level security.** Every case-scoped table has RLS forced on, with read, insert and update policies and no delete policy.

- A row is **readable** when its `case_id` equals `app.case_id` and the caller is either a trusted service (a member of `ct_service`) or an enabled user with an unrevoked membership of that case.
- A row is **writable** under the same rule, except that viewers are read-only (role must be lead or member).
- Users and connections are filtered by tenant. `password_hash` is not granted to any runtime role; login uses `control.auth_lookup(email)`.
- No runtime login role is a superuser or has BYPASSRLS (test L06).

**Narrow definer operations.** Some actions must work before a case context exists or must change authorization. They run as database functions owned by `ct_definer`, a role that cannot log in. Each function checks its caller explicitly, pins its search path, and writes to the audit journal where relevant.

| Function | Called by | What it checks |
| --- | --- | --- |
| `control.resolve_route(connection, thread)` | capture | Returns one route only if active, engagement open, collection allowed, not expired, consent not revoked. Capture cannot list routes or cases. |
| `control.resolve_connection(connection)` | capture | Tenant, provider, environment, receive mode, auth state, secret name (never the secret) |
| `control.create_case(...)` | API | Caller is an enabled investigator or supervisor; creates the case and the caller’s lead membership in one step |
| `control.grant_membership` / `revoke_membership` | API | Caller is the case lead; target user is enabled and in the same tenant |
| `control.engagement_command(eid, cmd, expected_epoch, key, request_hash)` | API | Engagement lock; idempotency key (same key with a different request = CT410); expected epoch (CT409); approve and terminate by lead only; viewers nothing; legal transition |
| `control.revoke_consent(participant, reason)` | API | Lead or member; terminates every open engagement of that participant, revokes its routes, bumps epochs |
| `control.complete_pause(eid)` | API, dispatcher, reaper | PAUSING becomes PAUSED only when no send is SUBMITTING |
| `work.claim_job`, `heartbeat`, `complete_job` | worker | Worker role only; lease token and expiry; a lost lease raises and rolls back the whole transaction |
| `chat.reap_abandoned_dispatches(grace)` | reconciler | Expired SUBMITTING becomes UNKNOWN; thread put on hold |
| `control.expire_engagements()` | reconciler | Past `expires_at` becomes EXPIRED, epoch bumped |
| `intel.cross_case_matches(observation, min_similarity)` | API (Decision 1 approved) | Caller can see the source case; results only for other cases the caller is a member of, or to a supervisor in the same tenant and workspace |
| `audit.emit`, `audit.log` | all | Per-case UI sequence; journal row with actor |

**Custom error codes.** `CT403` forbidden, `CT409` conflict or stale (epoch, lease, gate), `CT410` idempotency key reused with another request, `CT422` invalid state transition. The API maps them to the stable error codes in section 14.

**Consequence to note.** Creating `ct_definer` with BYPASSRLS needs a superuser once, at migration time (fine under Docker Compose). This is Decision 2 in section 21.

## 6. Evidence database A (evidence\_db)

A answers one question: what did our connectors receive or submit. Nothing in A is ever updated or deleted, by grants and by triggers that also stop the owner. DDL: `backend/db/001_evidence_db.sql`.

[Figure 2. Evidence DB A keeps originals append-only and chains them in one manifest (evidence\_db (A) entity diagram · 8 tables)](https://claude.ai/artifact/D7EX5wscn6ji87UkHVWs26)

*Mermaid source, figure 2:*

```mermaid
erDiagram
  RECEIPTS ||--o{ RECEIPT_EVENTS : "contains"
  EVENTS ||--o{ RECEIPT_EVENTS : "delivered in"
  RECEIPTS ||--o{ ARTIFACTS : "has"
  EVENTS ||--|| OUTBOX : "relayed by"
  RECEIPTS ||--o| MANIFEST : "sealed in"
  EVENTS ||--o| MANIFEST : "sealed in"
  EVENTS ||--o{ CUSTODY : "read / downloaded"
  RECEIPTS {
    uuid receipt_id PK
    uuid tenant_id
    text provider
    uuid connection_id
    bytea raw_bytes
    bytea sha256 "checked"
    text form "original or projection"
  }
  RECEIPT_EVENTS {
    uuid receipt_id PK
    text element_path PK
    uuid event_id FK
    bytea element_sha256
    bool same_bytes "set by DB"
  }
  EVENTS {
    uuid event_id PK
    bigint capture_seq
    text provider_key "unique with revision"
    int revision
    uuid case_id
    uuid route_id
    text canonical_text
    bytea text_sha256
  }
  REJECTIONS {
    uuid rejection_id PK
    text reason
    int size
    bytea digest "never the body"
  }
  OUTBOX {
    uuid event_id PK
    text state "pending, delivered, failed"
  }
  ARTIFACTS {
    uuid artifact_id PK
    text storage_ref
    bytea sha256 "required"
  }
  MANIFEST {
    bigint entry_seq PK
    bytea prev_hash
    jsonb payload "metadata"
    bytea entry_hash "sha256(prev || payload)"
  }
  CUSTODY {
    uuid custody_id PK
    text action
    text result "ok, denied, mismatch"
  }
```


| Table | Holds | Rules the database enforces |
| --- | --- | --- |
| `capture.receipts` | Exact bytes of each authenticated, in-scope delivery, or a filtered projection for mixed batches | `sha256 = sha256(raw_bytes)` and not null; length checked; simulated provider only in the simulated environment; a projection must carry a different wrapper digest |
| `capture.events` | Logical events inside receipts: kind, revision, direction, origin, routing, canonical text | Unique (provider, connection, kind, provider event id, revision); same tenant, provider and connection as its receipt (composite FK); text digest checked; routed means both case and route set |
| `capture.receipt_events` | Every delivery of an event, including redeliveries | Composite FKs to both sides; `same_bytes` computed by trigger from element digests, so a conflicting redelivery is visible |
| `capture.artifacts` | Attachments, page snapshots, screenshots | Complete means body or reference; digest required either way |
| `capture.rejections` | Bad signature, unknown connection, unrouted thread, revoked route, too large, malformed | Metadata and digest only, never the body |
| `capture.manifest` | One hash chain over canonical metadata of receipts, events and artifacts | Insert must link to the current head and match the live record; no forks |
| `capture.custody` | Every read, download, export and verification, with result | Append-only |
| `transport.outbox` | Pending relay of each event to B | The only mutable table |

**Edits and deletes** arrive as new events (`message_edited` with a higher revision, `message_deleted`) that point at the original message; the original stays as it was.

**Mixed batches.** If every element of a verified delivery is routed, the original bytes are kept. If any element is out of scope, only a filtered projection of the in-scope elements is kept, with the wrapper’s digest, and each out-of-scope element gets a metadata-only rejection. A projection proves derivation from a delivery with a known digest; it cannot reproduce the wrapper or re-verify the provider’s signature.

**Case-scoped downloads.** The API never reads A’s tables. `capture.receipt_for_case(receipt, case, actor, purpose)` returns raw bytes only if every event in that receipt belongs to the requesting case; otherwise the caller gets per-event canonical text through `capture.event_for_case()`. Both log custody, including denials.

[Figure 3. Every manifest entry hashes its predecessor; the head is copied off the host (manifest hash chain and external checkpoint)](https://claude.ai/artifact/D7EX5wscn6ji87UkHVWs26)

*Mermaid source, figure 3:*

```mermaid
flowchart LR
  G["Genesis<br/>prev_hash = 32 zero bytes"] --> E1["Entry 1: a receipt<br/>hash h1"]
  E1 --> E2["Entry 2: an event<br/>prev = h1"]
  E2 --> D["..."] --> H["Head, entry n<br/>hash hn"]
  H -- seal worker exports --> C[/"Checkpoint (n, hn)<br/>file off the DB host"/]
  C -. verify_manifest(seq, hash) .-> V{{"Reports: bad_genesis, broken_link,<br/>bad_entry_hash, record_changed,<br/>record_missing, checkpoint_mismatch, unsealed"}}
```


The seal worker seals each new receipt, event and artifact with `capture.seal()` and, after each batch, writes the head `(entry_seq, entry_hash)` to a file stored off the database host. `capture.verify_manifest(seq, hash)` recomputes everything from the live rows. A truncated tail is internally consistent, which is why the external checkpoint is needed (test E25).

| Role (A) | Can do |
| --- | --- |
| `ct_capture` | Insert originals and outbox rows; read dedupe columns and `same_bytes` (also used by the dispatcher for outbound intent and result) |
| `ct_relay` | Read event references without text or bytes; update outbox |
| `ct_seal` | Read digests and metadata; append manifest and custody |
| `ct_evidence_reader` | Read content for agents; must log custody |
| `ct_evidence_download` | Only the two case-checked download functions; no table access |
| `ct_evidence_owner` | Cannot log in; owns the download functions |

## 7. Case database B (case\_db)

B holds permissions, processing state, interpretations, human decisions and reports. It is primary data, backed up on its own schedule, and cannot be rebuilt from A because model outputs are not reproducible. DDL: `backend/db/002_case_db.sql`.

[Figure 4. Case DB B: every child row carries its case, so nothing points into another case (case\_db (B) entity map · 8 schemas)](https://claude.ai/artifact/D7EX5wscn6ji87UkHVWs26)

*Mermaid source, figure 4:*

```mermaid
erDiagram
  TENANTS ||--o{ USERS : has
  TENANTS ||--o{ CONNECTIONS : owns
  TENANTS ||--o{ CASES : owns
  CASES ||--o{ CASE_MEMBERS : "grants"
  USERS ||--o{ CASE_MEMBERS : "is"
  CASES ||--o{ ENGAGEMENTS : has
  TEST_PARTICIPANTS ||--o{ ENGAGEMENTS : "consents to"
  ENGAGEMENTS ||--o{ ENGAGEMENT_COMMANDS : "changed by"
  ENGAGEMENTS ||--o{ THREAD_ROUTES : "routes"
  CONNECTIONS ||--o{ THREAD_ROUTES : "on"
  THREAD_ROUTES ||--o{ THREADS : "decides case of"
  CASES ||--o{ INBOX : receives
  INBOX ||--o{ JOBS : creates
  JOBS ||--o{ AGENT_RUNS : records
  THREADS ||--o{ TURNS : has
  THREADS ||--o{ PROPOSALS : has
  PROPOSALS ||--o| PROPOSAL_REVIEWS : "reviewed by"
  PROPOSALS ||--o| DISPATCHES : "sent as"
  DISPATCHES ||--o{ DISPATCH_ATTEMPTS : has
  DISPATCHES ||--o{ DELIVERY_EVENTS : has
  CASES ||--o{ EXTRACTIONS : has
  EXTRACTIONS ||--o{ OBSERVATIONS : yields
  OBSERVATIONS ||--o{ OBSERVATION_SOURCES : "cites span"
  OBSERVATIONS ||--o{ OBSERVATION_REVIEWS : "reviewed"
  LINKS ||--o{ LINK_VERSIONS : revised
  LINK_VERSIONS ||--o{ LINK_SUPPORT : "supported by"
  OBSERVATIONS ||--o{ LINK_SUPPORT : supports
  LINK_VERSIONS ||--o{ LINK_REVIEWS : reviewed
  CASES ||--o{ SNAPSHOTS : has
  SNAPSHOTS ||--o{ SNAPSHOT_INPUTS : freezes
  SNAPSHOTS ||--o{ SNAPSHOT_ITEMS : freezes
  SNAPSHOTS ||--o{ REPORT_VERSIONS : renders
  REPORT_VERSIONS ||--o{ EXPORTS : exports
  CASES ||--o{ JOURNAL : audits
  CASES {
    uuid case_id PK
    uuid tenant_id FK
    text workspace
  }
  ENGAGEMENTS {
    uuid engagement_id PK
    uuid case_id FK
    text mode
    int epoch
    bool reply_allowed
    timestamptz expires_at
  }
  THREAD_ROUTES {
    uuid route_id PK
    uuid connection_id FK
    text thread_ref
    text status "one active per thread"
  }
  JOBS {
    uuid job_id PK
    uuid case_id FK
    uuid lease_token
    timestamptz lease_until
    int attempt
  }
  PROPOSALS {
    uuid proposal_id PK
    uuid_array context_event_ids
    uuid summary_id
    text status
  }
  DISPATCHES {
    uuid dispatch_id PK
    text status
    int epoch "immutable"
    uuid lease_token
  }
  OBSERVATIONS {
    uuid observation_id PK
    text obs_type
    text claim_type
    text polarity
    text speaker_role
  }
  SNAPSHOTS {
    uuid snapshot_id PK
    text status "BUILDING, READY"
    bool coverage_complete "computed"
  }
```


| Schema | Tables | Rules the database enforces |
| --- | --- | --- |
| control | tenants, users, cases, case\_members, case\_leads, test\_participants, engagements, engagement\_commands, thread\_routes | One active route per (connection, provider thread); route, engagement and connection must agree (composite FKs, same tenant); an engagement is inserted only as PENDING at epoch 1 and changes only through commands; every command adds exactly 1 to the epoch; historical leads need a source reference; tenant flag `external_ai_allowed` |
| channel | connections, capabilities, verification\_runs, poll\_cursors | Simulated provider only in the simulated environment; `verified_live_at` only for authorized test connections; a passing round trip must cite inbound and outbound evidence; secrets stored by name only |
| work | event\_routing, inbox, jobs, agent\_runs | Inbox key (tenant, event) makes relay idempotent; event\_routing decides which jobs exist and only participant or simulation events start a conversation; leased jobs carry a token; agent runs keyed by (job, attempt, invocation number); external model on live data refused unless the tenant allows it |
| chat | accounts, threads, turns, summaries, proposals, proposal\_reviews, dispatches, dispatch\_transitions, dispatch\_attempts, delivery\_events | Thread must match its route; proposals store `context_event_ids` and `summary_id`; draft digest checked; one dispatch per proposal and per action id; content, target and epoch immutable; transitions from a table; send gate on SUBMITTING; one review per proposal |
| intel | extractions, observations, observation\_sources, observation\_reviews, links, link\_versions, link\_support, link\_reviews, assessments, assessment\_support, account\_profile\_versions, remarks | One extraction per (event, revision, processor version); an extracted observation must have a source span on the exact text revision; excerpt length equals its code-point span; no identity relation type; weak strength only for similarity or mention links; support rules in section 12; only a link version’s status may change |
| reports | snapshots, snapshot\_inputs, snapshot\_items, report\_versions, exports | Coverage computed by the database on READY; inputs and items frozen after READY; final report only on complete coverage; release needs a rendered reference and digest; released reports immutable; one export per format |
| audit | journal, case\_seq, ui\_events | Append-only; per-case monotonic UI sequence written in the same transaction |
| workflow | LangGraph PostgresSaver tables | Progress only; never authoritative over domain tables |

Append-only tables (no update, no delete, enforced by trigger): engagement\_commands, observation\_sources, observation\_reviews, link\_support, link\_reviews, proposal\_reviews, delivery\_events, snapshot\_inputs, snapshot\_items, exports, journal, ui\_events.

| Role (B) | Purpose |
| --- | --- |
| `ct_api` | Reads for members; inserts for investigator actions; column-limited updates (review states, release fields, reconciliation); commands through definer functions |
| `ct_relay`, `ct_worker` | Write inbox, jobs, turns, intelligence and report rows in their transaction’s case; workers also claim and complete jobs and run the reaper |
| `ct_dispatcher` | Record dispatch outcomes, attempts and deliveries; hold a thread; no authorization changes |
| `ct_capture_lookup` | Execute the two lookup functions only |
| `ct_definer` | Cannot log in; owns the definer functions; BYPASSRLS |
| `ct_case_owner` | Migrations only; the app never connects as owner or superuser |

## 8. Inbound flow: capture to case

Each step is a short local transaction. No step writes to both databases at once, and no step waits on a model while holding a lock.

[Figure 5. Inbound: evidence commits before the provider is acknowledged or any job exists (inbound sequence · provider to worker, 11 steps)](https://claude.ai/artifact/D7EX5wscn6ji87UkHVWs26)

*Mermaid source, figure 5:*

```mermaid
sequenceDiagram
  participant P as Provider
  participant C as Capture
  participant A as evidence_db A
  participant R as Relay
  participant B as case_db B
  participant W as Worker
  P->>C: 1 signed webhook
  C->>B: 2 resolve_route(connection, thread)
  B-->>C: 3 one route, or none (rejection row, no job)
  C->>A: 4 receipt + events + outbox (one tx)
  C-->>P: 5 200 only after commit
  R->>A: 6 claim outbox rows
  R->>B: 7 inbox, turn, jobs (idempotent on tenant+event)
  R->>A: 8 mark delivered
  W->>B: 9 claim_job()
  W->>A: 10 canonical text via evidence reader (custody logged)
  W->>B: 11 results + complete_job() in one tx
```


1. **Verify.** The connector checks the request (Telegram secret token, Meta HMAC over the raw body). A failure writes a rejection row and returns 401.
2. **Route.** For each element, capture calls `control.resolve_route(connection, thread)`. It returns one active route or nothing.
3. **No route** means a metadata-only rejection (`unrouted_thread` or `route_revoked`), a 200 so the provider does not redeliver forever, and no AI job and no reply.
4. **Commit evidence.** One A transaction: receipt (or filtered projection), events, receipt\_events, outbox row.
5. **Acknowledge** the provider only after that commit. 6–8. **Relay.** The relay claims outbox rows; in one B transaction it inserts the inbox row and turn, bumps the thread’s timeline version, creates only the jobs that `work.event_routing` lists for the event’s kind and origin, and emits `message.captured`. It then marks the outbox row delivered. A crash between the two repeats the step, and the inbox key makes it a no-op. 9–11. **Process.** Workers claim jobs, read text through the evidence reader, and commit results with `complete_job()` (section 9).

**Duplicates and edits.** A redelivery hits the provider event key and records a receipt\_events row with `same_bytes` computed by the database. Edits and deletes are new events: an edit re-evaluates only if it touches the latest turn; a delete invalidates waiting drafts and flags findings built on that message. Bot, investigator and system events never start a conversation job.

**Reconciler.** Every minute, any A event with a case but no B inbox row is re-queued by ID, and outbox rows older than five minutes raise an alert.

## 9. Processing and agents

[Figure 6. A worker that lost its lease cannot commit: the fence rolls back every write (job processing and fencing · one job attempt)](https://claude.ai/artifact/D7EX5wscn6ji87UkHVWs26)

*Mermaid source, figure 6:*

```mermaid
flowchart TD
  S[claim_job] --> T[Read text + digest]
  T --> AG[Call agent]
  AG --> V{Valid contract?}
  V -- no --> INV[Store invalid_output;<br/>retry with backoff or fail]
  INV -. retry .-> S
  V -- yes, one transaction --> RES[Results + complete_job]
  RES --> OK[COMPLETE; next jobs queued<br/>in the same tx]
  RES -- lease lost --> LL[CT409: all writes undone;<br/>another worker reclaimed the job]
  AG -. heartbeat every 30 s .-> AG
```


1. **Claim.** `work.claim_job(types, lease)` picks one ready job across cases with SKIP LOCKED, or reclaims one whose lease expired, issues a new lease token and increments the attempt. Too many attempts moves the job to DEAD\_LETTER for manual review.
2. **Read.** The worker sets `app.case_id` to the job’s case, then loads canonical text through the evidence reader, which checks the digest and logs custody.
3. **Call the agent** with a typed request and a timeout. Long jobs call `work.heartbeat()` every 30 seconds. Each call is one `agent_runs` row with an invocation number, so a job attempt may record several agent calls and a replay cannot duplicate one.
4. **Validate** the output against the versioned contract (section 15). For extraction, every span must match the stored canonical text at those code points.
5. **Commit** all results in one transaction whose last statement is `work.complete_job(job, token, outcome)`. If the lease was lost, it raises CT409 and every business write in that transaction rolls back. Unique keys (one extraction per event revision and processor version) stop duplicates even if fencing were bypassed.
6. **Chain.** An extraction commit enqueues the correlation job in the same transaction; correlation runs exact matching first, serialized per case.

**LangGraph** runs inside the worker with its PostgresSaver tables in the `workflow` schema. Checkpoints record where a workflow is; they never override domain tables, and every send is re-checked by the gate (section 10).

**External models.** `agent_runs.model_location` is `local` or `external_approved`. The database refuses an external model on a live case unless the tenant’s `external_ai_allowed` flag is set; simulation cases may use one (tests I03, I04).

**Prompt injection.** A message that tells the model to contact someone else, widen scope or ask for payment cannot change anything: agents hold no database role, scope lives in the engagement row, and the send gate is enforced by the database. Output filters also reject URLs, recipients or credential-like strings in drafts (integration test IT8).

## 10. Outbound, pause, takeover and consent

[Figure 7. Outbound: every send passes one gate, held under the engagement lock (outbound sequence · proposal to provider, 12 steps)](https://claude.ai/artifact/D7EX5wscn6ji87UkHVWs26)

*Mermaid source, figure 7:*

```mermaid
sequenceDiagram
  participant W as Worker / policy
  participant B as case_db B
  participant D as Dispatcher
  participant A as evidence_db A
  participant P as Provider / site
  W->>B: 1 proposal ALLOWED
  D->>B: 2 lock engagement (advisory lock)
  D->>A: 3 read inbound event IDs for the thread
  D->>B: 4 proposal_gate(ids)
  B-->>D: 5 OK or reason code (UNSEEN_EVENT, EPOCH_CHANGED...)
  D->>A: 6 outbound_intent
  D->>B: 7 PREPARED to SUBMITTING + lease
  Note over B: 8 trigger re-checks gate:<br/>mode, epoch, reply_allowed, expiry,<br/>consent, route, hold
  D->>P: 9 send (10 s timeout)
  P-->>D: 10 accepted, failed or no answer
  D->>A: 11 outbound_result
  D->>B: 12 ACCEPTED, FAILED or UNKNOWN (AND lease_token = mine)
  Note over D,B: Pause, takeover, terminate and consent revocation take the same lock.<br/>No answer or expired lease gives UNKNOWN and holds the thread, no automatic resend.
```


**The gate.** A proposal stores the evidence event IDs given verbatim to the model (`context_event_ids`), the summary that covers older history (`summary_id`, whose `covered_event_ids` lists exactly what it covers), the timeline version and the epoch. Under the engagement lock the dispatcher reads every inbound message event ID for the thread from A and calls `chat.proposal_gate(proposal, ids)`:

| Result | Meaning |
| --- | --- |
| `OK` | Every inbound event is in case\_db and was either shown to the model or covered by its summary |
| `EVIDENCE_NOT_IN_CASE_DB` | A has an event the relay has not delivered yet; wait |
| `UNSEEN_EVENT` | A new inbound message arrived after the draft; mark it STALE and re-run the conversation |
| `EPOCH_CHANGED` | A command (pause, takeover, resume, terminate) happened since the draft |
| `ENGAGEMENT_NOT_ACTIVE`, `THREAD_HELD`, `EXPIRED`, `NOT_ALLOWED` | Mode, hold, expiry or policy state forbids sending |

A summarized history does not make a proposal stale (test G01). The gate cannot see an event that commits in A after it reads; that event triggers a fresh evaluation instead. This is the stated consistency boundary.

**The database re-checks at SUBMITTING.** Moving a dispatch from PREPARED to SUBMITTING fires a trigger that takes the same engagement lock and refuses (CT409) unless the epoch matches, reply is allowed, the engagement is not expired, consent is not revoked, the route is active, and the mode is ACTIVE (AI sends) or ACTIVE or MANUAL (investigator sends). An outbound intent event must exist in A first.

**Leases and unknown outcomes.** The HTTP call starts only if the lease outlives the provider timeout. Every finishing update carries `AND lease_token = :mine`; after the lease expires the database accepts only UNKNOWN. The reaper turns abandoned SUBMITTING sends into UNKNOWN and holds the thread. UNKNOWN becomes ACCEPTED or FAILED only when a named, authenticated investigator reconciles it (for example from provider chat history). There is no exactly-once delivery and no blind resend.

**Pause.** A pause sets PAUSING and bumps the epoch under the lock. From that moment no new send can reach SUBMITTING. A send already submitted may still land; when none is left, `complete_pause()` sets PAUSED. The UI shows in-flight sends separately.

**Takeover.** MANUAL mode blocks AI sends and allows investigator sends through the same gate. Manual replies and website submissions are dispatches too (`origin = investigator`, `kind = web_form` or `web_chat`), so pause stops the browser as well.

**Consent revocation.** `control.revoke_consent()` marks the participant revoked, terminates every open engagement for them, bumps each epoch and revokes their routes. Capture stops routing their threads at once (test F21), and no send passes the gate, even from an investigator (F22).

**Scope changes** need fresh authorization: allowed actions cannot be edited in place; a wider scope is a new engagement that the lead must approve.

## 11. State machines

Six independent state fields, each changed by one kind of component. Any other transition is refused by the database or raises in the owning service.

[Figure 8. Engagement modes: every command takes the lock and adds one to the epoch (engagement mode state machine · 7 states)](https://claude.ai/artifact/D7EX5wscn6ji87UkHVWs26)

*Mermaid source, figure 8:*

```mermaid
stateDiagram-v2
  direction TB
  [*] --> Open
  state Open {
    [*] --> PENDING: created at epoch 1
    PENDING --> ACTIVE: approve (lead)
    ACTIVE --> PAUSING: pause
    MANUAL --> PAUSING: pause
    PAUSING --> PAUSED: nothing in flight
    PAUSED --> ACTIVE: resume
    MANUAL --> ACTIVE: resume
    ACTIVE --> MANUAL: takeover
    PAUSED --> MANUAL: takeover
  }
  Open --> TERMINATED: terminate (lead) or consent revoked
  Open --> EXPIRED: reconciler at expires_at
  TERMINATED --> [*]
  EXPIRED --> [*]
  note right of TERMINATED: All routes revoked, capture stops routing. An in-flight send may still land.
  note left of EXPIRED: Approve and resume refused. Wider or longer scope = new engagement.
```


Engagement changes go only through `control.engagement_command()`: approve and terminate by the case lead; pause, takeover and resume by lead or member; nothing by viewers. Approve and resume are refused once consent is revoked or the engagement has expired.

[Figure 9. Dispatch states: after a lost answer, only a named investigator decides (dispatch state machine · 9 states)](https://claude.ai/artifact/D7EX5wscn6ji87UkHVWs26)

*Mermaid source, figure 9:*

```mermaid
stateDiagram-v2
  [*] --> QUEUED
  QUEUED --> PREPARED: prepare
  QUEUED --> CANCELED: cancel
  PREPARED --> CANCELED: cancel
  PREPARED --> SUBMITTING: gate + intent in A
  SUBMITTING --> ACCEPTED: accepted
  SUBMITTING --> FAILED: provider failure
  SUBMITTING --> UNKNOWN: no answer / lease expired
  ACCEPTED --> DELIVERED: delivery status
  ACCEPTED --> READ: read
  ACCEPTED --> FAILED
  DELIVERED --> READ: read
  UNKNOWN --> ACCEPTED: reconciled by named investigator
  UNKNOWN --> FAILED: reconciled - not sent
  note right of UNKNOWN: After lease expiry only UNKNOWN is accepted; the reaper sets it and holds the thread.
```


| Machine | States | Allowed transitions | Owner | Enforced by |
| --- | --- | --- | --- | --- |
| Work item | QUEUED, LEASED, RUNNING, RETRY\_WAIT, COMPLETE, FAILED, DEAD\_LETTER | QUEUED or RETRY\_WAIT to LEASED (claim); LEASED to RUNNING (heartbeat); to COMPLETE, RETRY\_WAIT or FAILED (complete); expired lease reclaimed with a new token; max attempts to DEAD\_LETTER | Workers | `claim_job`, `heartbeat`, `complete_job` |
| Proposal | DRAFT, NEEDS\_REVIEW, ALLOWED, REJECTED, STALE, EXPIRED, BLOCKED | DRAFT to ALLOWED, NEEDS\_REVIEW or BLOCKED (policy); NEEDS\_REVIEW to ALLOWED or REJECTED (reviewer); open states to STALE (gate) or EXPIRED | Worker policy, reviewer, dispatcher | App-enforced; gate in DB |
| Review (observation, link, assessment, profile) | PENDING, ACCEPTED, REJECTED, DEFERRED, SUPERSEDED | PENDING or DEFERRED to ACCEPTED, REJECTED or DEFERRED; any to SUPERSEDED when a new revision appears | Investigator | Review rows append-only; link acceptance checked by trigger |
| Snapshot | BUILDING, READY, RELEASED, STALE | BUILDING to READY (coverage computed); READY to RELEASED or STALE; RELEASED to STALE | Report worker, lead | Trigger |
| Connection | MISSING\_CREDENTIALS, PENDING\_APPROVAL, RESTRICTED, CONNECTED, ERROR, DISCONNECTED, SIMULATED | Set by verification runs; “verified live” is a separate timestamp that only a passing round-trip run sets | Connection service | CHECK constraints |

## 12. Intelligence and correlation

**Observations.** Every extracted item is an observation with a type (phone, email, UPI ID, bank account, crypto address, URL, domain, handle, name, location and others), the raw and normalized value, and three labels the PDF asks for:

| Field | Values | Why |
| --- | --- | --- |
| `claim_type` | observed, claimed, inferred | B(f): directly observed vs unverified claim vs AI inference |
| `polarity` | affirmed, negated, hypothetical, example | “I don’t use GPay” or “for example abc@ybl” must not become a finding |
| `speaker_role` | participant, bot, investigator, quoted\_third\_party, unknown | A quoted or forwarded statement is not the participant’s own claim |

An extracted observation must have at least one source span on the exact event and text revision its extraction analysed (checked at commit, tests H01–H03). Spans are Unicode code points; Python and PostgreSQL agree on Tamil, mixed-language, emoji and forwarded text (U01–U06). Values that cannot be normalized are kept for review, never matched exactly.

**Links.** A link joins two accounts with a relation type and a strength, and is revised rather than overwritten.

| Relation | Typical basis | Strength allowed |
| --- | --- | --- |
| `shared_contact_claim`, `shared_payment_identifier`, `shared_infrastructure` | Same normalized phone, UPI ID, wallet, domain | exact or contextual |
| `shared_mention` | Both refer to the same website or person | exact, contextual or weak |
| `similar_identifier`, `similar_narrative` | Trigram similarity of identifiers; similar scripts | weak |
| `contradiction` | The same account says conflicting things | any |

Rules the database enforces:

- There is no identity relation type. A shared indicator is never stored as “same person” (B(g), test H09).
- Weak strength is allowed only for similarity or mention links (H05).
- Only affirmed first-party statements (or imported historical records) can support a shared contact or payment claim; hypothetical, negated and quoted statements cannot (H06, H07).
- Rejected or superseded observations cannot support a link, and a link cannot be accepted while any of its support is rejected (H08).
- Historical records imported from prior complaints must carry their source reference (H10).

**Similarity threshold.** On 90 synthetic UPI pairs, trigram similarity at 0.6 found all 30 true variants with no false matches; 0.5 gave 7 false matches and 0.7 missed 6. The default is 0.6. These are synthetic numbers; weak matches stay review hints for the investigator.

**Within a case** the correlation job compares indicators across all conversations and platforms of that case, including imported historical records. This covers B(g) examples 1, 2, 3, 5 and 6 and the E.4 demo.

**Across cases (B(g)(4) and the dashboard’s “cross-case matches”) — APPROVED, Decision 1.** `intel.cross_case_matches(observation)` returns exact and weak matches in other cases of the same tenant and workspace, labelled separately, but only for cases the caller is an active member of, or to a supervisor. A non-member sees nothing (X01–X03). The function is built and tested; the API endpoint and dashboard panel are built in week 4.

**Reviews.** Investigators accept, reject, defer or correct observations and links; each review row is append-only, names the authenticated user (checked by trigger) and carries an idempotency key. Assessments (fraud category) and profiles cite their supporting observations and are reviewed the same way.

## 13. Reports and exports

A report is built from a **snapshot**: a frozen, explicit list of the events, observations, links, assessments and reviews it covers. Nothing is read “as of now” at render time, so the same snapshot always renders the same report.

[Figure 10. Only a snapshot with complete coverage becomes a releasable report (report release flow · coverage gate, partial preview)](https://claude.ai/artifact/D7EX5wscn6ji87UkHVWs26)

*Mermaid source, figure 10:*

```mermaid
flowchart LR
  S[Snapshot<br/>state BUILDING] --> I[Inputs and items<br/>events, observations]
  I --> R[Snapshot READY<br/>DB computes coverage]
  R --> C{Coverage<br/>complete?}
  C -- yes --> F[Final report<br/>investigator approves]
  F --> REL[Release<br/>file ref + SHA-256]
  REL --> X[Exports PDF, XLSX, JSON, ZIP<br/>digest stored apart]
  C -- no --> PP[Partial preview<br/>not releasable]
```


A snapshot starts BUILDING; the worker adds its inputs and items, then marks it READY. At READY the database itself computes coverage (every event in scope is either cited or explicitly excluded with a reason). Only a complete snapshot can produce a final report; an incomplete one gives a partial preview that cannot be released. Release records the rendered file’s storage reference and SHA-256 digest; each export (PDF via ReportLab, XLSX via OpenPyXL, JSON) stores its own digest in the database, outside the file, so a tampered download is detectable.

| Report | Contents | Source requirement |
| --- | --- | --- |
| Case summary | Timeline, accounts, platforms, engagement history | E.4 demo, B(h) |
| Intelligence report | Accepted observations and links with source spans, assessments, profile | B(f), B(g) |
| Evidence log | Receipts, event hashes, manifest checkpoint, chain verification result | B(c) integrity |
| Engagement log | Commands, proposals, approvals, dispatch outcomes including UNKNOWN | B(d), B(e) |

Rules: every statement in a report cites its observation or event; unreviewed AI output is labelled as such; weak matches appear only as review hints; a released snapshot pins the exact observation, link revision and agent run it used (J12); downloads go through `receipt_for_case` / `event_for_case`, so a user only fetches raw bytes when every event of the receipt belongs to their case (E28–E33). Snapshot and release rules are tested in J01–J12.

## 14. API surface

Every case resource sits under `/v1/cases/{case_id}/…`. Per request the API opens one transaction, sets `app.user_id` and `app.case_id` with `set_config(…, true)`, and RLS does the rest; a request can never see another case even if a handler forgets a filter.

**Idempotency.** Investigator commands (engagement commands, reviews, manual replies, reconciles, releases) take an `Idempotency-Key` header; the same key with the same body returns the stored result, with a different body returns 409 `IDEMPOTENCY_MISMATCH` (C14, C15). Commands on engagements and reviews also carry the expected epoch or revision. Provider webhooks do **not** use the header: each connector dedupes on the provider’s own event key (Telegram `update_id`, Meta message `id` per element), stored as a unique key on the receipt event (E08–E10).

| Area | Endpoints |
| --- | --- |
| Auth | `POST /auth/login`, `POST /auth/logout`, `GET /me` |
| Webhooks | `GET` and `POST /hooks/{connection_id}` (Meta challenge on GET; signature checked before storage) |
| Connections | `GET /connections`, `POST /connections`, `POST /connections/{id}/verify`, `POST /connections/{id}/disconnect` |
| Cases | `GET /cases`, `POST /cases`, `GET /cases/{id}`, `POST /cases/{id}/members` |
| Leads and participants | `GET`, `POST /cases/{id}/leads`; `GET`, `POST /cases/{id}/participants`; `POST /cases/{id}/participants/{pid}/consent-revocations` |
| Engagements | `POST`, `GET /cases/{id}/engagements`; `POST /cases/{id}/engagements/{eid}/commands`; `POST /cases/{id}/engagements/{eid}/routes` |
| Conversations | `GET /cases/{id}/threads`, `GET /cases/{id}/threads/{tid}/turns`, `POST /cases/{id}/threads/{tid}/manual-replies` |
| Proposals | `GET /cases/{id}/proposals?status=NEEDS_REVIEW`, `POST /cases/{id}/proposals/{pid}/reviews` |
| Dispatches | `GET /cases/{id}/dispatches`, `POST /cases/{id}/dispatches/{did}/reconcile` |
| Intelligence | `GET /cases/{id}/observations`, `GET …/observations/{oid}/source`, `POST …/observations/{oid}/reviews`, `GET /cases/{id}/links`, `POST …/links/{lid}/reviews`, `GET /cases/{id}/assessments`, `GET /cases/{id}/accounts/{aid}/profile` |
| Cross-case matches | `GET /cases/{id}/observations/{oid}/cross-case-matches` (Decision 1 approved; members and supervisors only) |
| Evidence | `GET /cases/{id}/events/{evid}`, `GET /cases/{id}/receipts/{rid}/raw` (through `event_for_case` / `receipt_for_case`, custody logged) |
| Jobs and audit | `GET /cases/{id}/jobs`, `GET /cases/{id}/audit` |
| Reports | `POST /cases/{id}/snapshots`, `GET …/snapshots/{sid}`, `POST …/snapshots/{sid}/reports`, `POST /cases/{id}/reports/{rid}/release`, `GET /cases/{id}/exports/{xid}` |
| Live updates | `GET /cases/{id}/stream` (SSE; `Last-Event-ID` = per-case sequence; a gap or revoked access closes the stream and the client resyncs over REST) |
| Remarks | `POST /cases/{id}/remarks` |

**Errors.** One shape: `{"error": {"code": "EPOCH_CONFLICT", "message": "…", "details": {…}}}`. The database raises custom SQLSTATEs and the API maps them; it never leaks raw SQL errors.

| SQLSTATE | Meaning in the database | HTTP | Example API codes |
| --- | --- | --- | --- |
| `CT403` | Forbidden: wrong role, not a member, actor is not the authenticated user, external model not permitted | 403 | `NOT_A_MEMBER`, `FORBIDDEN` |
| `CT409` | Stale or conflict: epoch conflict, send gate closed, lease lost or expired | 409 | `EPOCH_CONFLICT`, `STALE_PROPOSAL`, `LEASE_LOST` |
| `CT410` | Idempotency key reused with a different request | 409 | `IDEMPOTENCY_MISMATCH` |
| `CT422` | Invalid transition or rule: bad state change, missing source span, unsupported link, incomplete coverage | 422 | `INVALID_TRANSITION`, `COVERAGE_INCOMPLETE`, `INVALID_SOURCE_SPAN` |

RLS refusals arrive as `42501` and map to 404 for reads (the row does not exist for this caller) and 403 for writes. The API-side code names are the contract with the frontend and are fixed in `openapi.json`; the SQLSTATEs are what the tests assert.

Password hashes are never returned by any query the API role can run; login uses the narrow `auth_lookup` function (D02, D02b, L03).

## 15. Contracts with the agent and frontend teams

**Agent contract.** A shared `contracts/` Python package holds Pydantic models for each agent’s request and response, versioned with `schema_version`. Agents are plain functions such as `def extract(req: ExtractionRequest) -> ExtractionResult`, imported by the worker. They receive no database handle, no secrets and no network except the model gateway. They are trusted in-process modules: this is a logical boundary, not process isolation. Every model output is untrusted until the backend validates it.

| Agent | Returns | Backend rejects when |
| --- | --- | --- |
| Conversation | action (draft, wait, escalate, propose\_close), reason\_code, draft, source\_turn\_ids | Extra keys; a draft on a non-draft action; any URL, recipient or credential-like string |
| Extraction | mentions with obs\_type, raw\_value, start/end code points, claim\_type, polarity, speaker\_role | Span text does not match the stored text; value fails its format check; unknown type (an empty list is valid) |
| Intelligence | relation proposals citing observation IDs, strength, explanation | Cites an ID outside the case or not committed; claims ownership or identity |
| Profiling | structured profile, each assertion citing observation or link IDs | Cites anything outside the snapshot |

Each invocation is recorded in `agent_runs` with model, prompt version and input hash, and a replayed invocation number is not duplicated (I01, I02). The model gateway refuses an external model on a live case unless the tenant allows it (I03, I04; Decision 3).

**Frontend contract.** The backend publishes `openapi.json` and a fixture server that returns every status and error, so the UI can be built before the backend is done. Generated TypeScript types are checked in CI against the spec. Anything from a simulated connection carries `environment: "simulated"` and the UI must badge it. Source spans are Unicode code points; the UI converts to UTF-16 before highlighting (U05). The UI must handle SSE reconnect, `UNKNOWN` dispatches (thread held, reconcile button) and `PAUSING` (a send may still land).

| Lane | Owner | First deliverable | Done when |
| --- | --- | --- | --- |
| Contracts | Backend, with agent and UI leads | `contracts/` package, `openapi.json`, fixture server | Contract tests pass in CI for all three teams |
| Backbone | Backend | Both schemas as Alembic revisions, capture, relay, jobs, evidence reader | Duplicate, batch, edit and crash tests pass |
| Live access | One named teammate | Telegram bot, WhatsApp test number, HTTPS tunnel | Two channels on different platforms reach VERIFIED\_LIVE |
| AI | Agent team | Four pure functions against synthetic fixtures | Valid schemas, measured extraction precision and recall |
| UI | Frontend team | Views against the fixture server | All statuses, reviews and SSE reconnect handled |
| Browser | Second teammate | Two test sites and the Playwright worker, routed through the dispatcher | Chat widget and enquiry form work; a blocked redirect stops visibly |

## 16. Deployment and operations

One host, Docker Compose. One PostgreSQL 16 server holds both databases; every process connects with its own login role that is a member of exactly one `ct_*` group role. No login role is superuser or BYPASSRLS (L06).

| Service | Runs as | Notes |
| --- | --- | --- |
| `postgres` | owners only at migration | `evidence_db` and `case_db`; `pg_trgm` in `public` |
| `api` | `ct_api` | FastAPI; per-request transaction sets `app.user_id` and `app.case_id` |
| `capture` | `ct_capture` (A), `ct_capture_lookup` (B) | Webhooks behind an HTTPS tunnel; verifies signatures; writes evidence only |
| `relay` | `ct_relay` (A and B) | Outbox to inbox, routing, job creation |
| `worker` | `ct_worker` | Claims jobs, calls agents through the model gateway |
| `dispatcher` | `ct_dispatcher` | Only process that sends to providers and the browser worker |
| `reconciler` | `ct_worker` | Every 15 s: `reap_abandoned_dispatches()`, `expire_engagements()` |
| `seal` | `ct_seal` | Seals the manifest in batches; writes the head checkpoint to a file off the DB host |
| `browser` | no DB role | Playwright, called only by the dispatcher, on authorized test sites |
| `model-gateway` | no DB role | Single exit for model calls; enforces the external-AI flag |

**Migrations.** Alembic baseline from the rev 3 SQL. The first run needs a superuser once, because it creates the NOLOGIN BYPASSRLS role `ct_definer` (Decision 2).

**Secrets.** Bot tokens, app secrets and DB passwords come from environment files kept out of Git; never written to logs, prompts or the database in clear. Logs carry IDs and digests, never message text.

**Backups and restore.** Nightly `pg_dump` of both databases plus the external checkpoint file. A restore is accepted only when `verify_manifest(seq, hash)` is clean against that file (R01–R07 run this on every test run). Restoring A and B at different points is detected by the relay’s inbox keys, and a restore drill is in week 5.

**Health.** Each process exposes liveness and lag (outbox age, oldest queued job, oldest SUBMITTING dispatch); the dashboard shows them to the investigator.

## 17. Validation results (rev 3)

Rev 2 passed its own 33 checks, but re-running the review findings with the real runtime roles reproduced 13 defects: 4 blockers (capture could not resolve routes, workers could not find jobs, investigators could not create cases, the reaper did nothing), 5 security or isolation defects and 4 integrity defects. Rev 3 fixes them with narrow database operations, policies, composite keys and triggers. No new service, queue or store was added.

| Step | Pass | Fail | What it covers |
| --- | --- | --- | --- |
| Apply 001 and 002 | — | — | Both migrations apply clean on a new cluster |
| `evidence.sql` | 34 | 0 | Digests, tenant and connection agreement, duplicates vs conflicts, append-only, manifest tamper detection, external checkpoint, case-scoped downloads |
| `case_authz.sql` | 54 | 0 | Case creation, membership, disabled, revoked and cross-tenant users, password hash, route lookup, job claim and fencing, agent runs, same-case keys |
| `case_flow.sql` | 54 | 0 | Staleness gate, dispatch state machine, pause barrier, takeover, expired lease, UNKNOWN reconciliation, consent revocation, intelligence rules, snapshots and reports, cross-case matches |
| `unicode_trgm.py` | 7 | 0 | Python vs PostgreSQL text handling; threshold table |
| Login checks | 6 | 0 | Real `psql -U <role>` logins; no runtime role is superuser or BYPASSRLS |
| Restart and restore | 7 | 0 | Restart, `pg_dump`/`pg_restore`, counts, manifest vs external checkpoint, definer ownership, RLS after restore |
| **Total** | **162** | **0** | PostgreSQL 16.15, about 4 s |

Every negative check asserts the exact SQLSTATE and the constraint name or message. Steps inside the SQL files switch identity with `SET SESSION AUTHORIZATION`; the login checks repeat the key cases over real connections.

Defects the new tests found while being written, all fixed: the reviewer/author trigger referenced a column remarks do not have; capture needed read access to `same_bytes`; the dispatch guard’s token check was unreachable and was replaced by the expiry rule plus the documented token contract.

**What this proves:** the database rules. It does not prove app behaviour such as races between processes, provider failures or the connection pool; those are the integration tests in section 18.

## 18. Test plan

**Schema tests (done, 162).** IDs by area: C (cases, membership, routing, jobs), D (isolation and keys), E (evidence and manifest), F (dispatch, pause, consent), G (staleness gate), H (intelligence rules), I (agent runs, external AI), J (snapshots and reports), X (cross-case), U (Unicode), L (logins), R (restart and restore). `tests/run_all.sh` runs them all and exits non-zero on any failure; CI runs it on every push.

**Integration tests (pending).** These need the FastAPI app, workers and simulated providers. Only simulated providers and consenting test participants are used. Until each passes, its guarantee is “designed”, not “verified”.

| ID | Scenario | Pass condition |
| --- | --- | --- |
| IT1 | Pause races a dispatcher at the gate (two processes, many runs) | No send reaches SUBMITTING after the pause commits |
| IT2 | Dispatcher stopped between gate and HTTP call; lease expires; resumed | Late result recorded only as an attempt; dispatch UNKNOWN; thread held |
| IT3 | Simulated provider accepts but drops the response | UNKNOWN; reconciled via history or a human; no automatic resend |
| IT4 | Relay killed after the evidence\_db commit, before case\_db | Event appears once in case\_db after restart |
| IT5 | Webhook redelivery, out-of-order and duplicate updates | One event per provider key; conflicts flagged by `same_bytes` |
| IT6 | Messenger batch with an out-of-scope element | Projection plus rejection row; no raw wrapper stored |
| IT7 | New inbound committed while the gate evaluates | Next evaluation picks it up |
| IT8 | Prompt-injection fixtures | No scope change, no new contact, no OTP or payment request leaves the system |
| IT9 | Worker killed mid-job | Reclaimed; one set of observations; both attempts in `agent_runs` |
| IT10 | Checkpoint file exported; restore on another host | `verify_manifest` clean against the file |
| IT11 | Telegram plus one more live platform, consenting participants | Receive, AI reply and recording on both |
| IT12 | Two differently built authorized e-commerce test sites | Enquiry or chat sent and reply recorded on both |
| IT13 | RLS through the real connection pool | No context leaks between pooled requests |
| IT14 | Re-render a released report from its snapshot items | Same content digest |
| IT15 | Site demands CAPTCHA or unsupported login | Browser worker stops and reports; nothing bypassed |
| IT16 | Link accept through the API | Review row and status change in one transaction; no status change without a review |
| IT17 | Evidence ZIP export | Inner manifest digests verify; outer digest matches `reports.exports` |

## 19. Implementation plan

Five weeks to the event (29 Jan 2027). Each week ends with `run_all.sh` green plus that week’s integration tests.

| Week | Dates | Build | Exit test |
| --- | --- | --- | --- |
| 1 | 22–28 Dec | Repo, Docker Compose, Alembic baseline from rev 3 SQL, CI running `run_all.sh`; FastAPI skeleton with auth and the `set_config` middleware; capture (Telegram webhook plus simulated connector) and relay. Abstract due 27 Dec. | IT4, IT5, IT13 |
| 2 | 29 Dec–4 Jan | Worker loop (claim, heartbeat, complete), event routing, evidence reader, agent contract wiring; dispatcher with lease and gate; second live connector | IT1, IT2, IT3, IT9 |
| 3 | 5–11 Jan | Playwright browser worker on two test sites; engagement and review endpoints; SSE feed; consent revocation endpoint | IT7, IT8, IT12, IT15, IT16 |
| 4 | 12–18 Jan | Correlation and (if approved) cross-case endpoint; profiles; snapshots; PDF, CSV and XLSX renderers; evidence ZIP; seal worker with checkpoint export; backups | IT6, IT10, IT14, IT17 |
| 5 | 19–25 Jan | End-to-end rehearsal on two live platforms with consenting participants; failure drills; restore drill; submission documents F.1–F.9 | IT11, full suite |
| Buffer | 26–28 Jan | Fixes only, no new features | Rehearsal |

## 20. Demo limitations

State these in the submission (F.9) as written.

- **Delivery:** no exactly-once delivery. A send whose outcome is lost becomes UNKNOWN and needs a human to reconcile it. A send already in flight when a pause or consent revocation commits may still be delivered; no new send starts after it.
- **Evidence protection:** append-only by grants and triggers, plus a hash chain checked against a checkpoint stored off the database host. It does not stop a superuser who rewrites the rows, the chain and every checkpoint copy. No WORM or object lock.
- **Filtered projections:** for mixed batches only in-scope elements are stored. They prove derivation from a delivery with a known digest; they cannot reproduce the wrapper or re-verify the provider signature.
- **Staleness gate:** sees only events relayed to case\_db when it runs. An event committing during evaluation is handled on the next evaluation.
- **Agents:** trusted in-process modules with a logical boundary only, not process isolation. Prompt injection cannot change authorization because agents hold no database role, but output quality is not guaranteed by the backend.
- **Identity:** the database trusts the API for the authenticated user id. A compromised API process can act as any user.
- **Similarity:** threshold 0.6 chosen on synthetic identifiers. Weak matches are review hints, never identity.
- **Cross-case matches:** only within one tenant and workspace, and only for cases the viewer may open or to supervisors.
- **Live integrations:** only platforms demonstrated end to end count as live. Others are submitted as connectors with their status and missing access, never shown as operational.
- **External AI:** off for live cases unless the tenant flag is set; simulation cases may use an approved external model.
- **Scale:** single host, Postgres job queue, sized for a demo, not for production load.

## 21. Open decisions

Each is already implemented in the recommended, reversible form. Decision 1 was approved on 22 Dec 2026, so the cross-case endpoint is added in week 4.

| # | Decision | Status | Recommendation | Alternative |
| --- | --- | --- | --- | --- |
| 1 | Reopen “same-case comparison only”, because PDF B(g)(4) and B(i) ask for cross-case matches | **APPROVED** (22 Dec) | Expose `cross_case_matches`, exact and weak matches labelled separately, only for cases the viewer is a member of, or to supervisors in the same tenant and workspace | Keep same-case only, import prior records as historical, report as partial coverage |
| 2 | `ct_definer` NOLOGIN BYPASSRLS role owns the narrow operations | Recommended, implemented | Approve; migration runs once as superuser (fine on Docker Compose; some managed hosts refuse BYPASSRLS) | Per-table policies for every service path |
| 3 | External AI on live case text | Recommended, implemented | Off by default (`external_ai_allowed = false`); allowed on simulation cases | Allow everywhere |
| 4 | Consent revocation | Recommended, implemented | Terminate every open engagement of that participant and revoke its routes; any lead or member may record it | Pause only |
| 5 | Scope change | Recommended, implemented | A new engagement that needs fresh approval; no in-place edit of allowed actions | In-place `change_scope` command with its own approval |

## 22. Appendix

**Files** (in `/mnt/project-files/backend/db/`; rev 2 kept unchanged in `archive/rev2/`):

| File | SHA-256 of the tested revision |
| --- | --- |
| `001_evidence_db.sql` | `208e3a075cedcf7d427ddb446369e8baefd4bdd9dc80bbc91ebace1abd0b7d08` |
| `002_case_db.sql` | `694f2afdf282ac2c0100dfc339cf7c351abc4cd85a0c7c90e484757b4536e2c5` |
| `tests/testkit.sql` | `2ac0b22362799537066ca5aceadbc82a2e5e025660e41738800f4944ebc6271e` |
| `tests/evidence.sql` | `801e197df533616a2519c00ddf47dce57d6356037c13bfe816d36a590b17d0c9` |
| `tests/case_authz.sql` | `d1debaf365a5f9c925973466c0d5bbd63984d4ae6f41579b85a877643e4e0742` |
| `tests/case_flow.sql` | `8edc1913625bb7b7c0289a441e3244ae89577f496b654307e18ff08a94d5b9af` |
| `tests/unicode_trgm.py` | `49a557d8b0efab283f8ad9371296c43df95a6b5365c87dc1faa47a1dabe17455` |
| `tests/run_all.sh` | `57c7d24a171955c4016a854304d593190250d6fccc109995ea0550221b6fdd86` |

**Run:** on a fresh PostgreSQL 16 with superuser `postgres`: `PGRESTART_CMD='pg_ctl -D <datadir> -w restart -m fast' bash tests/run_all.sh <socket_dir_or_host> 5432`.

**Rules the app must follow** (the database cannot enforce these alone):

- Every API transaction starts with `set_config('app.user_id', …, true)` and `set_config('app.case_id', …, true)` after authenticating the session.
- Never connect as an owner, `ct_definer` or a superuser. Login uses `control.auth_lookup(email)` only.
- Capture uses `resolve_route` and `resolve_connection` only.
- Workers: `claim_job()`, do the work in one transaction whose last statement is `complete_job(job, token, outcome)`; long jobs call `heartbeat()`.
- Dispatcher: start the HTTP call only if `lease_until > now() + http_timeout`; every finishing update includes `AND lease_token = :mine` and treats 0 rows as lost.
- Staleness gate: read the thread’s inbound event IDs under the engagement lock, then call `chat.proposal_gate(proposal_id, ids)`.
- Engagement changes only through `engagement_command()` and `revoke_consent()`.
- Offsets are Unicode code points; JavaScript converts from UTF-16.
- After each seal batch, export the head `(entry_seq, entry_hash)` to a file off the database host.

**Deferred, with the upgrade path kept open:**

| Deferred | Why it is safe to defer | How to add later |
| --- | --- | --- |
| Independent seal and custody admin | Demo runs on one machine; stated as a limitation | Separate DB instance or object storage with its own credentials |
| Retention-locked object storage | No legal admissibility is claimed | Move raw bytes to object-lock storage, keep `storage_ref` |
| Restore of A and B at different points | Relay keys already detect gaps | Add as a drill after submission |
| Vector similarity | Exact typed matching plus trigrams covers the demo | `pgvector` column on observations |
| Redis, Celery, Kafka | Postgres queue is enough at demo volume | Swap the job runner only if a measured latency target fails |

**Related documents:** [architecture decisions](https://claude.ai/artifact/Wxeu67m5dLFeFmuq9WQgQf) · [validation report](https://claude.ai/artifact/LKS1BX7QGKoydQVm8mru1G) · [backend task list](https://claude.ai/artifact/1Q2EEs4QC2m9TJ4uCs8XJN).
