# CyberTrace FastAPI backend and database design

Dec 22, 2026 · @BUVANESH S

## Short answers

- **Which database engine:** PostgreSQL 16, one server, two databases. Nothing else stores application state: no Redis, no vector store, no second queue.
- **Which schema:** revision 3 as tested (162 checks), plus a small rev 4 for what the team split added (uploads, approved sources, extra agent types, one correlation run per case). The schema is written in SQL and applied by migrations; the Python code does not generate it.
- **Where each database is used:** `evidence_db` holds the untouched originals and only capture, relay, seal, the evidence reader and the download functions touch it. `case_db` holds everything else (cases, permissions, jobs, conversations, findings, reports, audit, LangGraph progress), and every process except seal uses it.
- **Where PostgreSQL runs:** in Docker Compose on the same machine as the backend, for development and for the demo. Not on a managed cloud database for now (section 1 explains why).
- **FastAPI shape:** one codebase, a modular monolith split by domain, started as several processes (api, capture, relay, worker, dispatcher, reconciler, seal, browser). Each process logs in with its own database role and sees only what that role allows.

This document builds on the frozen revision 3 design ([complete design doc](https://claude.ai/artifact/D7EX5wscn6ji87UkHVWs26)) and does not change it. It adds the FastAPI side and the rev 4 additions. The existing FastAPI and Qwen code has not been shared yet; when it is, section 10 says how to fold it in.

## 1. Where PostgreSQL runs

| Environment | Where | Notes |
| --- | --- | --- |
| Your laptop (development) | `postgres:16` container in Docker Compose, data on a named volume | Port bound to `127.0.0.1` only. Fresh databases from migrations in under a minute. |
| Teammates (agents, UI) | They do not need PostgreSQL | They work against fixtures and the mock API server. Anyone who wants the full stack runs the same Compose file. |
| CI | Throwaway PostgreSQL 16 service per run | Runs migrations plus the 162 checks on every push. |
| Demo machine | Same Compose file on the machine that runs the backend and Qwen (or one VM) | Data volume backed up nightly; the manifest checkpoint file is written to a different disk or a USB drive. |

**One server, two databases.** `evidence_db` and `case_db` sit on one PostgreSQL server but are separate databases with separate roles, so a bug or a compromised role in one cannot read the other with a SQL join. One server keeps backup and operations simple at demo scale; splitting them onto two servers later is a configuration change, not a redesign.

**Why not a managed database (Supabase, RDS, Neon) for now.** Revision 3 creates one `NOLOGIN BYPASSRLS` role (`ct_definer`) that owns the narrow privileged functions, and that needs a superuser once at migration time; several managed hosts refuse it. Managed hosting also puts case data on a third-party server, which the organizer’s condition D.9 asks us to restrict. Local Docker meets both and costs nothing. If the organizers require cloud hosting, a single VM with the same Compose file is the fallback.

**Settings worth fixing from day one:** UTC time zone; `pg_trgm` installed in `public`; `max_connections` around 100 (more than enough: see section 6); `statement_timeout` set per role rather than globally; WAL archiving off for the demo (nightly `pg_dump` is enough), logging of slow queries over 500 ms.

## 2. Processes and which database each uses

One Python package, one Docker image, several entrypoints. Each process gets its own login user that belongs to exactly one revision 3 group role per database, so the database itself limits what a bug in that process can do.

| Process | Started as | Job | evidence\_db role | case\_db role | Scale by |
| --- | --- | --- | --- | --- | --- |
| **api** | `uvicorn cybertrace.api:app` | REST + SSE for the dashboard; investigator commands; uploads | `ct_evidence_download` (two case-checked functions only) | `ct_api` | More uvicorn workers |
| **capture** | `uvicorn cybertrace.capture:app` | Public webhook endpoint for providers; upload and web-page intake; writes originals | `ct_capture` | `ct_capture_lookup` (route lookup functions only) | More workers; it is stateless |
| **relay** | `python -m cybertrace.relay` | Moves outbox rows from A into case\_db inbox, routing and jobs | `ct_relay` | `ct_relay` | One is enough; two are safe |
| **worker** | `python -m cybertrace.worker --types ...` | Claims jobs, runs LangGraph graphs, calls agents through the model gateway, validates and commits | `ct_evidence_reader` | `ct_worker` | More worker processes; split by job type |
| **dispatcher** | `python -m cybertrace.dispatcher` | The only sender: messaging providers and the browser worker, through the send gate | `ct_capture` (outbound intent and result) | `ct_dispatcher` | One per provider rate limit |
| **reconciler** | `python -m cybertrace.reconciler` | Every 15 s: reaps lost sends to UNKNOWN, expires engagements | none | `ct_worker` | One |
| **seal** | `python -m cybertrace.seal` | Hash-chains new evidence into the manifest; writes the checkpoint file | `ct_seal` | none | One |
| **browser** | `python -m cybertrace.browser` | Playwright, controlled browser; takes instructions only from the dispatcher | none | none | One per concurrent site session |
| **model gateway** | in-process library, or `python -m cybertrace.gateway` if shared | Single exit to Qwen: queue, limits, timeouts, JSON checks | none | none | Bounded by GPU |
| **migrate** | `alembic -n evidence upgrade head`, `alembic -n case upgrade head` | Applies schema; runs once per deploy | owner | owner | Not a runtime process |

Rules that follow from this table:

- **No process holds two powers it does not need.** The API can never write originals; capture can never read case data; workers can never send; the dispatcher can never change permissions.
- **No runtime role is a superuser or has BYPASSRLS.** Only the migration step uses the owner roles.
- **The browser and the model gateway have no database access at all.** They receive inputs and return results; the calling process writes.

## 3. Code layout and layering

A modular monolith: the code is split by business domain, and each domain has the same four layers. Domains talk to each other only through their service functions, never by reaching into another domain’s tables.

```
cybertrace/
  core/            config, logging, errors (SQLSTATE -> HTTP), security, ids, clock
  db/              engines and pools per role, transaction helpers, set_case_context
  contracts/       shared Pydantic package (agents, events, API) -- versioned, used by Members 2-4
  api/             FastAPI app: routers mounted under /v1, auth dependencies, SSE
  capture/         FastAPI app for provider webhooks and intake (separate port)
  domains/
    cases/         cases, members, leads, participants, consent
    engagements/   engagement commands, routes, scope
    connections/   connections, capabilities, verification runs, status page
    evidence/      evidence reader, downloads, custody, verify
    conversations/ threads, turns, summaries, proposals, reviews
    dispatch/      dispatches, attempts, reconciliation
    intelligence/  extractions, observations, links, assessments, profiles, remarks
    reports/       snapshots, report versions, exports, renderers
    uploads/       document intake for Member 2           (rev 4)
    sources/       approved-source registry for Member 3  (rev 4)
    audit/         journal, UI event sequence
  connectors/      telegram, whatsapp, messenger, simulated, upload, web -- one interface
  orchestration/   job runner, event routing, LangGraph graphs, checkpointer
  gateway/         model gateway: Qwen client, queue, limits, output validation
  agents/          conversation and profiling (yours); adapters for Members 2-4's packages
  workers/         entrypoints: relay, worker, dispatcher, reconciler, seal, browser
migrations/
  evidence/        Alembic tree for evidence_db (rev 3 SQL as the baseline)
  case/            Alembic tree for case_db
tests/             unit, contract, schema (the 162 checks), integration (IT1-IT17)
```

**Four layers per domain:**

| Layer | File | Does | Never does |
| --- | --- | --- | --- |
| Router | `router.py` | Parse the request, call one service function, map the result | Open transactions, write SQL, call agents |
| Service | `service.py` | Business rules, one transaction per command, idempotency, audit | Know about HTTP |
| Repository | `repo.py` | SQL only, using SQLAlchemy Core against the existing tables | Business decisions |
| Schemas | `schemas.py` | Pydantic request and response models for this domain | Database access |

**Why SQLAlchemy Core and not ORM models:** the schema is already written and tested in SQL, with triggers, row-level security and definer functions doing real work. Core gives typed queries without a second, drifting copy of the schema in Python, and makes the calls to `claim_job`, `engagement_command` and the other functions explicit. Pydantic models describe what goes in and out of the API and the agents.

## 4. Request lifecycle

*Diagram: Every request runs in one transaction that carries the user and the case (API request lifecycle · one transaction, one error shape)*

Request · cookie or bearer\
Authenticate · session to user id\
Open transaction · set user and case\
Idempotency check · key + body hash\
Service + SQL · rules, definer calls\
Audit + feed row · same transaction\
Commit · all or nothing\
Response · JSON, one error shape\
Rollback · SQLSTATE to HTTP\
any error

1. **Authenticate.** Investigators log in with email and password (checked through `control.auth_lookup`, never by reading the hash table). The session is an HTTP-only, same-site cookie holding a random session id stored server-side; the UI never sees a token it could leak. Service-to-service calls inside Docker do not go through the API.
2. **Open one transaction and set the context.** A FastAPI dependency takes a connection from the `ct_api` pool, begins a transaction, and sets `app.user_id` and, for any route under `/v1/cases/{case_id}/`, `app.case_id`, both transaction-local. Row-level security then filters every query. Because the settings end with the transaction, a pooled connection can never carry one user’s case into another request.
3. **Idempotency.** Investigator commands carry an `Idempotency-Key` header. The same key and body returns the stored result; the same key with a different body returns 409. Webhooks are not handled here: capture deduplicates on the provider’s own event id.
4. **Service and SQL.** The service applies the business rules and calls repositories and, where revision 3 requires it, the definer functions (`engagement_command`, `grant_membership`, `revoke_consent` and so on).
5. **Audit and live feed in the same transaction.** Every state change writes its audit journal row and its per-case UI sequence row before commit, so the dashboard’s SSE feed can never show something that was rolled back, or miss something that was committed.
6. **Commit or roll back.** Any database error rolls everything back and is mapped to one JSON error shape (`CT403` to 403, `CT409` and `CT410` to 409, `CT422` to 422, RLS refusals to 404 on reads).

**Live updates (SSE).** `GET /v1/cases/{id}/stream` reads `audit.ui_events` after the client’s `Last-Event-ID`. A gap or lost membership closes the stream, and the client reloads over REST. No in-memory pub/sub is needed; PostgreSQL `LISTEN/NOTIFY` can wake the stream early.

**Long work never runs inside a request.** A request that starts something slow (an upload, a report, a correlation) writes a job row and returns 202 with the job id. The worker does the work.

## 5. Database map: schema by schema

Two databases, ten PostgreSQL schemas. A schema here is a named folder of tables inside one database; it groups tables by purpose and lets grants be given per folder.

### evidence\_db: originals only, append-only

| Schema | Tables | Holds | Written by | Read by |
| --- | --- | --- | --- | --- |
| `capture` | receipts, receipt\_events, events, rejections, artifacts, manifest, custody | Raw provider deliveries, uploaded files and web snapshots with SHA-256; canonical message text; the hash chain; who read what | capture, dispatcher (outbound), seal | worker via evidence reader; API via the two download functions |
| `transport` | outbox | One row per new event waiting to be relayed | capture | relay |

Rules: nothing is updated or deleted (triggers enforce it, even for the owner); every row has a digest; nothing here is an AI output.

### case\_db: everything that can change, behind row-level security

| Schema | Main tables | Holds | Written by | Read by |
| --- | --- | --- | --- | --- |
| `control` | tenants, users, cases, case\_members, case\_leads, test\_participants, engagements, engagement\_commands, thread\_routes | Who may do what, on which case, with which consenting participant, in which scope | api (through definer functions) | everyone, filtered by RLS |
| `channel` | connections, capabilities, verification\_runs, poll\_cursors | Connected accounts and what each platform allows; live or simulated; verified round trips | api, capture | api (status page), dispatcher |
| `work` | event\_routing, inbox, jobs, agent\_runs | Which events start which jobs; the job queue with leases; every agent call | relay, worker | worker, api (job status) |
| `chat` | accounts, threads, turns, summaries, proposals, proposal\_reviews, dispatches, dispatch\_attempts, delivery\_events | Conversations, the AI’s proposed replies, human reviews, every send attempt and outcome | relay, worker, api, dispatcher | api, dispatcher, worker |
| `intel` | extractions, observations, observation\_sources, links, link\_versions, link\_support, reviews, assessments, account\_profile\_versions, remarks | Findings with exact source spans; relationships with strength; fraud assessments; profiles; human corrections | worker, api (reviews) | api, worker |
| `reports` | snapshots, snapshot\_inputs, snapshot\_items, report\_versions, exports | Frozen inputs for each report, coverage, released files and their digests | worker, api (release) | api |
| `audit` | journal, case\_seq, ui\_events | Every AI and investigator action; the per-case event sequence behind SSE | every writer, in the same transaction | api |
| `workflow` | LangGraph checkpoint tables | Graph progress only, never the source of truth | worker | worker |

### What goes where, in one line each

- A message, file or web page as received: `capture` in evidence\_db.
- Anything the AI says about it: `intel` or `chat` in case\_db, citing the evidence by id and digest.
- Anything a human decides: a review row in case\_db, append-only.
- Anything that must survive a crash mid-way: a job in `work.jobs`, never a Python variable.
- Anything shown live on the dashboard: an `audit.ui_events` row written with the change.

The two databases never join each other. The relay copies event references (ids, digests, thread, timestamps) from A into case\_db; text is read from A only through the evidence reader, which logs custody.

## 6. Connections, roles and drivers

**Driver: psycopg 3 everywhere.** SQLAlchemy 2.0 supports it (sync and async), and LangGraph’s PostgreSQL checkpointer requires it, so one driver covers both. The checkpointer wants its own connections in autocommit mode, so it gets a small separate pool rather than sharing the domain pool.

**Pools per process and role.** Each process creates one small pool per database role it uses, at start-up, from its own environment variables.

| Process | Pools (size) | Statement timeout |
| --- | --- | --- |
| api (per uvicorn worker) | case `ct_api` (10), evidence `ct_evidence_download` (2) | 5 s |
| capture | evidence `ct_capture` (5), case `ct_capture_lookup` (2) | 2 s |
| relay | evidence `ct_relay` (2), case `ct_relay` (2) | 5 s |
| worker (each) | case `ct_worker` (4), evidence `ct_evidence_reader` (2), checkpointer (2) | 30 s |
| dispatcher | case `ct_dispatcher` (3), evidence `ct_capture` (2) | 5 s |
| reconciler, seal | 1 to 2 each | 30 s |

That is well under 100 connections with two API workers and three workers, so PgBouncer is not needed. If it is ever added, it must run in transaction mode, which the transaction-local settings already support.

**Rules for every database call:**

- One transaction per command. Never hold a transaction open while waiting on the model, a provider or the browser.
- Set `app.user_id` and `app.case_id` with transaction-local `set_config` only. Never use session-level `SET`.
- Workers do the whole job in one transaction that ends with `complete_job`; if the lease was lost, everything rolls back.
- The dispatcher’s finishing update always includes its lease token and treats zero rows as “lost”.
- Passwords for the login roles come from environment variables or Docker secrets, never from the repository.

**Login users.** Create one login user per process (for example `cap_login` in role `ct_capture` and `ct_capture_lookup`). The group roles carry the permissions, and the login users carry passwords. Rotating a password then touches one process only.

## 7. Orchestration: jobs, LangGraph and the model gateway

**Two levels, each with one job.** The PostgreSQL job queue decides *what work exists and who holds it* (durable, leased, retried, visible). LangGraph decides *the steps inside one job* (nodes, branches, retries of a step). A job is the unit of crash safety; a graph is the unit of reasoning.

### Which event starts which job

The relay looks each new event up in `work.event_routing` and creates jobs with a deterministic `work_key`, so a replayed event cannot create a second job.

| Trigger | Job type | Graph and agents | Writes |
| --- | --- | --- | --- |
| Inbound message from a participant on an active engagement | `conversation` | extract (Member 3) → commit observations → analyse patterns (Member 3) → decide next action and draft (conversation agent, yours) → safety filter → proposal | observations, proposal |
| Inbound message on a paused, manual or unrouted thread | `extraction` only | extract → commit | observations; no reply |
| Document uploaded (rev 4) | `document_extraction` | Member 2’s evidence analysis agent → validate spans and digest → commit | extraction, observations |
| Approved source added (rev 4) | `source_fetch` then `extraction` | backend fetches and stores in evidence\_db → Member 3’s collection agent | evidence, observations |
| New committed observations in a case | `correlation` (one per case at a time) | Member 4’s correlation agent plus exact and trigram matching | link versions, support |
| Investigator asks for a profile or report | `profile`, then `report` | freeze snapshot → profiling and reporting agent (yours) → render files | profile version, report version, exports |
| Lost send, expired lease, expired engagement | `reconcile` (reconciler) | none | dispatch state, engagement state |

### LangGraph rules

- The graph’s thread id is the job id, so a retried attempt resumes from the last completed node.
- Nodes call agents as plain functions with typed inputs; agents get no database handle, no secrets and no network except the gateway.
- Domain writes happen in one final commit step together with `complete_job`, not inside individual nodes. A replay therefore cannot write twice.
- Checkpoints live in `case_db.workflow` and are progress markers only. If they are lost, the job reruns from the start and produces the same result.

### Model gateway (in front of Qwen)

| Concern | Design |
| --- | --- |
| Concurrency | A fixed number of in-flight calls to the local model (start with 2, set from the benchmark); everything else waits in a bounded queue |
| Priority | conversation replies first, then extraction, then correlation, then profiling and reports |
| Timeouts | Per call (for example 60 s for a reply); on timeout the job retries with backoff, and the conversation shows “waiting” rather than guessing |
| Output | Structured output requested; parsed against the agent’s Pydantic contract; one repair retry; otherwise recorded as `invalid_output` and nothing is committed |
| Record | Every call writes `agent_runs`: model name, prompt version, schema version, input hash, outcome |
| Data rules | Local model for live cases; an external model only for simulated cases and only if the tenant allows it |
| Backpressure | If the queue is full, low-priority jobs are not claimed; replies are never dropped |

## 8. Rev 4 schema additions

Small, additive changes only. Nothing that passes in revision 3 changes behaviour. Each addition gets its own tests before it merges.

| Change | Database | Why | Shape |
| --- | --- | --- | --- |
| Upload as a provider | evidence\_db | Member 2’s PDFs must be evidence first, with a digest computed on arrival | Receipts with provider `upload`, the file as an artifact, size and type recorded; extracted text stored as a new event revision |
| `intel.document_findings` (or reuse observations) | case\_db | Member 2’s structured findings with page and offset references | Prefer reusing observations with a `source_kind` of document and page number; add a table only if the findings do not fit |
| `control.approved_sources` | case\_db | Member 3’s approved sample sources, per case, with who approved them and when | URL or source reference, scope, approver, approved\_at, revoked\_at; RLS like other case tables |
| More job types | case\_db | New work: `document_extraction`, `source_fetch`, `browser_session` | Extend the `work.jobs.job_type` check |
| More agent names | case\_db | Agent runs for the new agents | Extend the `work.agent_runs.agent` check: `document_analysis`, `collection`, `communication_analysis`, `browser_navigator` |
| One correlation run per case | case\_db | Two extractions finishing together must not create duplicate links | `claim_job` skips a correlation job while another for the same case is leased |
| Session store | case\_db | Server-side login sessions | `control.sessions` (id hash, user, expires\_at, revoked\_at); no RLS needed beyond the API role |
| Idempotency results | case\_db | Stored responses for investigator command keys | `control.idempotency_keys` (key, user, request hash, response, created\_at) |

Job states, retries and the dead-letter state already exist in revision 3 and need no change.

## 9. Migrations, config, environments and scaling

**Migrations.** Two Alembic trees, one per database. The first revision of each is the tested revision 3 SQL, applied as-is; every later change is a hand-written SQL migration with its tests. The migration runs as the owner roles and, once, as a superuser to create `ct_definer`. Runtime processes never run migrations. CI applies both trees to an empty PostgreSQL and runs the 162 checks plus the new ones.

**Configuration.** One settings object (Pydantic settings) read from environment variables: database URLs per role, provider tokens and webhook secrets, model gateway URL and limits, file storage path, environment name (`dev`, `demo`). Secrets live in an untracked `.env` file or Docker secrets; the repository holds only `.env.example` with blank values.

**Environments.**

| Name | Purpose | Data |
| --- | --- | --- |
| dev | Daily work | Synthetic fixtures and the simulated connector only |
| demo | Rehearsal and the event | Authorized test accounts and consenting participants; nightly backup; checkpoint file off the database disk |

Simulated and live data never share a tenant, and every connection carries its environment label into the UI.

**Scaling, honestly.** The design avoids the things that stop a system growing (in-memory queues, global locks, unscoped queries, work inside requests), so each piece can scale on its own:

| Piece | First limit | How to grow |
| --- | --- | --- |
| Local Qwen | GPU throughput | Gateway queue and priorities; a second GPU or a smaller quantized model |
| Workers | CPU and model wait | Run more worker processes; `claim_job` uses `SKIP LOCKED`, so they never collide |
| API | Request rate | More uvicorn workers; nothing is stored in process memory |
| PostgreSQL | Write rate and connections | Indexes are already scoped by case; move the two databases to separate servers if needed |
| Dispatcher | Provider rate limits | One dispatcher per provider, respecting each platform’s limits |

We will test at demo scale only, and say so in the limitations.

## 10. Decisions and next steps

**Decided in this design (reversible):**

- PostgreSQL 16 in Docker Compose, one server, two databases; not a managed cloud database for now.
- Modular monolith with eight processes from one codebase; one login user per process.
- SQLAlchemy Core over the existing SQL schema; psycopg 3 as the only driver.
- Server-side cookie sessions for investigators.
- PostgreSQL job queue for durability, LangGraph for steps inside a job, one model gateway in front of Qwen.
- Rev 4 limited to the eight additive changes in section 8.

**Needs your input:**

- **The existing FastAPI and Qwen code.** Share it (repo link or files) and I will map it onto this layout: keep what fits the layers, move business logic out of routers, and replace any direct model calls with the gateway. If it is small, starting clean is likely faster.
- **Demo hardware.** Which machine runs Qwen and the backend on the day, and its GPU. This sets the gateway limits.

**Next steps (tasks 5 to 12 of the ordered checklist):**

1. Write contracts v0 and fixtures, starting with the normalized event and the extraction result, since Members 2 and 3 both depend on them.
2. Write the rev 4 migration and its tests.
3. Build the repo skeleton with this layout, the Compose file, both Alembic trees and CI.
4. Build the API skeleton: settings, pools, the transaction dependency, error mapping, login.
5. Build the model gateway and run the Qwen benchmark.
