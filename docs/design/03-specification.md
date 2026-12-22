# CyberTrace AI — Complete Problem Statement and System Specification

**TN Police Hackathon 2026 · Problem Statement 3 · Design baseline · 21 December 2026**

## 0. How to use this document

This document is a standalone handoff for developers, student teammates, reviewers and coding agents. It combines the verified organizer requirements with the architecture developed during project planning. Implementation status: design only. No live integration or application test has been completed.

- **REQUIRED** means a requirement established by the organizer's problem statement.
- **DESIGN** means a proposed implementation decision for CyberTrace AI.
- **DEPENDENCY** means an account, permission, service, or decision that must be obtained or verified.
- **DEMO** means an acceptance test in an explicitly authorized environment.
- The organizer's latest document takes precedence over this design if they conflict. Do not convert optional technologies into hackathon requirements.

### Primary source

Organizer: Cyber Crime Wing, Tamil Nadu Police.
Official PDF title: **Agentic AI-Powered Interactive Honeypots for Cybercrime Suspect Identification and Profiling.pdf** (12 pages, sections A–F).
[Problem statement folder](https://drive.google.com/drive/folders/1Cn_WnMkIEnHpegf3_R2QILqcmnFEIJ88) · [Announced problem statement link](https://bit.ly/TNPOLCCWHACKATHON2026).

All 12 pages of the organizer PDF were inspected in the public Drive viewer on 21 December 2026. The following is a comprehensive paraphrased requirement inventory, with page and section references. Consult the linked original PDF for its precise language. The folder also contains two other problem statements, which are outside this project's scope. No separate implementation-guidelines file was present in this folder.

The [event announcement mirror](https://www.pixnoy.com/post/6713223861335717602020/) and [event listing](https://eventopia.in/event/tn-police-hackathon-2026-2027-01-29-r04) report an abstract deadline of **27 December 2026** and the event on **29 January 2027**. Registration was announced at [this link](https://bit.ly/TNPOLICEHACKATHON2026). Confirm any updated dates, abstract format, team size, judging rubric and credential arrangements directly with the organizers; the PS does not specify these details.

## 1. Problem statement in plain language

Police investigators may receive complaints involving several online accounts, fraudulent storefronts and messaging channels. Investigators need to maintain authorized exchanges, collect clues already disclosed, compare those clues with known records and preserve the records supporting each inference. Manually switching among platforms, copying conversation text, tracing repeated indicators and writing reports is time-consuming.

The challenge is to develop a deployable application that integrates with actual communication interfaces, supports investigator-authorized AI engagements, processes conversation evidence and produces traceable intelligence under human supervision.

For the hackathon, run only with test accounts, consenting participants and explicitly authorized test websites. Use fictional investigation data. The intended result is an **investigative decision-support prototype** that produces reviewable account-level observations and associations. A shared identifier or AI classification cannot independently establish identity or guilt.

### Actors and entities

| Term | Meaning |
|---|---|
| Investigator | Authenticated operator who creates cases, authorizes engagements, reviews findings and exports reports |
| Supervisor | Optional proposed reviewer of sensitive actions and case access |
| Test participant | Consenting teammate or organizer-provided test user, using an approved account |
| Connected account | Authorized bot, business account, Page, professional account or test website session used by the application |
| Case | Container for one investigation and its authorized information |
| Lead | Preliminary complaint detail or account reference supplied by an investigator |
| Engagement | Bounded authorization for collection and interaction with a specific test participant/channel, with objective and expiry |
| Conversation/thread | Isolated sequence of turns on one platform associated with an engagement |
| Evidence | Original captured event bytes and artifacts, plus provenance |
| Observation | Derived structured description of a disclosed item and its context |
| Association | Reviewable potential link between accounts or observations |
| Profile | Evidence-linked account summary, with uncertainty and review status |
| Connector | Adapter translating a provider API or controlled website interface into common internal events |

## 2. Verified organizer requirements and traceability

Source references below point to sections/pages of the original PDF. The proposed module and demonstration column describes how we will satisfy each item.

| ID | Source | Requirement summary | Proposed module and proof |
|---|---|---|---|
| R01 | A, p1; B(a), pp1–2 | Operate through connected accounts on Messenger, Instagram DM, WhatsApp, Telegram, X and website communication interfaces; genuine inbound/outbound where permitted; track originating conversation, separate histories, multiple approved exchanges, links, identifiers, failures and limitations. | Connector registry, normalized event envelope, per-thread timeline, integration status screen. |
| R02 | B(b), pp2–3 | Discover seller/product/contact pages, handle varied layouts and communicate through supported chat, enquiry or seller interfaces. Capture page and interaction context. Adapt to layout changes beyond fixed scripts. Stop at unsupported login, CAPTCHA or other prohibited operations. | Two controlled websites and isolated Playwright worker; held-out layout variants and stop tests. |
| R03 | B(c), p3 | Case input includes case/complaint ID, suspected category, account/profile/messaging reference, phone/username/handle, URL, background, prior complaint/intelligence references; select account and authorize objective/scope. Outbound initiation only where supported and approved. | Case creation, lead table, test account mapping, engagement approval. |
| R04 | B(d), pp3–4 | Contextual autonomous replies, continuity, relevant next questions, adaptive response to new information and contradictions, avoid repetition, escalate/pause, maintain approved contact boundaries. | Conversation agent and policy gate; unscripted authorized test exchange. |
| R05 | B(e), pp4–5 | Four coordinated capabilities: conversation management, extraction, correlation and profiling/reporting; agents or AI tools acceptable if they coordinate and demonstrate autonomous decisions. | Four agent functions with three LangGraph workflows and shared typed results. |
| R06 | B(f), p5 | Extract disclosed names, aliases, phones, emails, social handles/profile URLs, Telegram/WhatsApp IDs, UPI/payment identifiers, voluntarily provided bank details, crypto addresses, URLs/domains, claimed locations, related people/accounts/organizations, products/services/schemes and other relevant digital identifiers. Preserve the source and distinguish observations, claims and inferences. | Validated structured observations with evidence offsets; demo uses synthetic examples, never solicits financial or authentication secrets. |
| R07 | B(g), pp5–6 | Compare across conversations/platforms and authorized historical records, distinguish exact matches from textual resemblance, detect contradictions. Shared information alone cannot identify a person. | Typed exact matching, scoped contextual comparison and reviewable link revisions. |
| R08 | B(h), p6 | Analyze possible fraud patterns including investment/trading, recruitment, task-based, e-commerce, customer-care impersonation, loan/financial-service and other online financial fraud; cite source statements and keep classifications reviewable. | Evidence-linked classification over fictional transcripts. |
| R09 | B(i), pp6–7 | Unified monitor for accounts, authentication/integration states, active/paused/completed exchanges, messages, AI actions, identifiers, related accounts/cross-case matches, alerts and pending approvals. Open history and intervene. | Dashboard, inbox, case timeline and connection panel. |
| R10 | B(j), p7 | Initial approval, configured limits, autonomy within those limits, human takeover, immediate pause/stop, correct extractions, accept/reject relationships, audit AI and operator actions; fresh approval outside scope. | Authorization epochs, dispatcher gate, append-only review revisions and action logs. |
| R11 | B(k), p7 | Produce account profiles containing platform IDs, disclosed aliases, contact/payment indicators, associated accounts/sites, claimed location, suspected pattern, significant findings, cross-platform matches, inconsistencies, open questions, sources and verification status. | Versioned profile records, facts and claims separated. |
| R12 | B(l), p8 | Preserve case/platform/account/conversation IDs, incoming and outgoing messages, provider IDs when available, timestamps, attachment references, AI actions, intervention, web activity, export time and SHA-256 export digests. Distinguish originals from summaries/corrections and log errors/delivery failures. | Evidence database, custody log, verified export manifest. |
| R13 | B(m), p8 | Human-readable report with case/platform/account details, summary/timeline, identifiers, correlations, suspected fraud category, evidence, unresolved/unverified information and investigator follow-up. PDF report and structured CSV/XLSX export. | Snapshot-based report renderer and spreadsheet writers. |
| R14 | B(n), pp8–9 | Extensible common connector interface for connect/auth, receive/send, permitted history, delivery/connection status, attachments, restrictions/errors; credential protection, account access limits and configurable external data transfer. | Connector protocol, scoped secret store, provider capability registry. |
| R15 | C, pp9–10 | Consolidated output fields listed below. | Case record and export schemas. |
| R16 | D, p10 | Authorized test environment only; no bypass, credential/OTP solicitation, unauthorized access, harmful payload delivery or transactions; protect data, show unavailable integrations honestly, preserve originals and treat AI findings as leads. | Scope enforcement, security tests and clearly separated simulation data. |
| R17 | E, p11 | At least two genuine end-to-end messaging/social integrations showing permitted inbound, AI-generated reply and record preservation. At least two differently structured authorized website tests. Remaining platforms require connector implementations, supported operations, real status and access requirements. | Telegram and WhatsApp preferred, Messenger/Instagram/X as documented adapters and fallback live candidates if available. |
| R18 | E, pp11–12 | Demonstrate adaptive autonomous conversation, multiple evidence-linked extractions, a shared indicator in separate test conversations, pause/manual review, relationship accept/reject, conversation and report exports. | End-to-end acceptance scenario in section 5. |
| R19 | F, p12 | Deliver the nine submission items listed in section 4. | Submission manifest and validated artifacts. |

**Critical external dependency from E(1), p11:** The organizers are expected to arrange test accounts and API access for integrations required in evaluation. Confirm this early. The PS allows two live platforms out of the listed choices. It does not require that the pair be Telegram plus WhatsApp, prescribe a vendor SDK or require every connector to be operational at demo time. Unverified adapters must remain explicitly labeled as such.

### Section C consolidated output schema

| Field | Representation |
|---|---|
| Case reference | Case/complaint ID |
| Platform | Messenger / Instagram / WhatsApp / Telegram / X / E-commerce |
| Account identifier | Provider-scoped connected or conversation account ID |
| Integration status | Connected / Restricted / Pending approval / Error, plus design-specific missing credentials or disconnected |
| Conversation status | Active / Paused / Completed / Failed |
| Conversation history | Inbound/outbound timeline with original references |
| AI actions | Decision summaries, messages and related actions |
| Extracted identifiers | Typed observations with source links |
| Associated accounts | Candidate connections and review state |
| Fraud classification | Suggested category with evidence |
| Behavioural findings | Relevant patterns and supporting record IDs |
| Identity information | Claimed details and verification state |
| Evidence reference | Original event and artifact references |
| AI assessment | Findings and supporting reasons |
| Human verification | Pending / Accepted / Rejected |
| Investigator remarks | Review notes, corrections and follow-up |
| Report export | PDF / CSV / XLSX |

## 3. Hard conditions and boundaries

- Use dedicated accounts that the operator is permitted to connect. The actual student demonstration is limited to consent-based test interactions, synthetic data and approved websites. Never contact actual investigative targets.
- The case and engagement record, not an LLM, authorizes collection or communication. Do not expand recipients, scope or tools automatically. Require investigator approval before starting; subsequent in-scope automatic replies are permitted.
- Follow platform terms, current API access rules, messaging windows and rate limits. No authentication, CAPTCHA or other access-control bypass. No passwords, OTPs, transactions, malicious content, unauthorized account access or stealth account impersonation.
- Preserve source records independently of interpretations and later revisions. Record blocked and failed operations. Never fabricate identity attribution, ownership, delivery or live integration status.
- Keep sensitive information in a restricted environment. Use local models or specifically approved handling for any external inference; external hosted models may be used for synthetic demos under a documented configuration.
- Protect data with access controls, limited retention, verified hashes and audit logs. The prototype makes no claim of legal admissibility or production forensic certification.

## 4. Official submission checklist (F, page 12)

| # | Organizer expects | Proposed deliverable |
|---|---|---|
| 1 | Functioning software and source | Reproducible repo / source ZIP |
| 2 | Install and deploy guide | README and compose configuration |
| 3 | Implemented connectors and documentation | INTEGRATIONS.md, adapter modules |
| 4 | APIs, permissions, external services | API inventory and capability matrix |
| 5 | Proof of genuine end-to-end integrations | Recorded live exchange, redacted connection evidence, source and delivery references |
| 6 | Demo accounts and authorized environment | Test accounts and consent/scope checklist, secrets supplied separately |
| 7 | Representative conversation and intelligence | Synthetic evidence and structured examples |
| 8 | Example investigation report | PDF with linked sources and verification states |
| 9 | Outstanding limitations and access needs | LIMITATIONS.md and actual verification results |

Optional additions: architecture drawings, evidence ZIP/manifest, CSV/XLSX exports, demo guide and test results. PDF and structured export functionality are required under B(m).

## 5. Complete process flow and demonstration

The following is our implementation flow. It is an architectural derivation of the requirements; the organizer's PDF describes required capabilities and demonstrations, and does not mandate this exact backend graph.

~~~mermaid
flowchart TD
  A["Investigator creates case"] --> B["Connect authorized test account"]
  B --> C["Approve objective and scope"]
  C --> D["Participant sends test message"]
  D --> E["Connector verifies event"]
  E --> F["DB A captures original and digest"]
  F --> G["Durable relay to DB B"]
  G --> H["Conversation graph"]
  G --> I["Intelligence graph"]
  H --> J["Draft or wait or escalate"]
  J --> K["Policy and dispatcher"]
  K --> L["Permitted reply on same channel"]
  L --> F
  I --> M["Extraction commit to DB B"]
  M --> N["Cross-conversation comparison"]
  N --> O["Investigator review"]
  O --> P["Profile and report snapshot"]
  P --> Q["PDF, CSV, XLSX and evidence export"]
~~~

### Walkthrough

1. Investigator logs in, opens CASE-DEMO-01 and supplies synthetic complaint notes, approved test participants and relevant prior records.
2. Connect test channels. Verify account ownership, supported functions and permitted conversation windows. Approve a specific engagement with expiry and limits.
3. Consenting test participant sends a message. The integration gateway receives it automatically. Verify authentication, account scope and event identity. Store an immutable capture before returning a successful acknowledgement.
4. An outbox relay registers the event in Case DB and creates durable processing jobs. Conversation and extraction may run in parallel; the reply path waits for any safety/classification prerequisite.
5. Conversation agent uses bounded history plus latest message, returns a draft or decision. Policy validates it; dispatcher alone may send within the approved test engagement. Record outbound attempts and provider responses.
6. Extraction agent proposes structured observations. Validate original source spans, normalization, contextual classification, and commit results in Case DB.
7. Correlation can run only after the extraction commit. Compare scoped historical observations; build evidence-backed candidate links and contradictions. Show shared mentions without assigning identity.
8. Investigator opens source evidence, reviews or excludes relevant observations and accepts/rejects the specific relationship. Profile agent generates a versioned summary.
9. Generate reports from a frozen snapshot with a complete capture and processing coverage check. Export original messages separately, with SHA-256 file manifests, audit record, PDF, CSV and XLSX.
10. Pause/takeover test during inference. Confirm stale draft cannot start a new dispatch. Distinguish an already submitted request from a newly authorized send.
11. Repeat with a second actual messaging platform, a controlled shopping site's chat widget and another site's enquiry form. Change a test layout and demonstrate adaptation or the explicit safe stop.

Example benign fixture: Test participant A says “Our contact is shop@example.com.” Test participant B says “Our shop also uses shop@example.com.” Both claims are labeled unverified. A third message uses that address only as an example. The report distinguishes a shared contact claim from illustrative text and supports evidence replay. Do not infer real ownership.

## 6. Messaging integration architecture

### Selected provider strategy

| Provider / interface | Official integration approach | Proposed priority | Main access constraint |
|---|---|---|---|
| Telegram | Bot API | First live test | Test participant must interact with the bot, and the bot only sees permitted updates |
| WhatsApp | Meta WhatsApp Business Platform Cloud API | Second live test | Test business phone number, permitted recipients, access token and message window |
| Facebook Messenger | Meta Messenger Platform, test Facebook Page | Implement adapter and potential fallback live test | Page permission, app access/review and conversation window |
| Instagram DM | Instagram API with Instagram Login, professional test account | Implement adapter and potential fallback live test | Professional account, messaging permission and test app access |
| X | X API v2 Direct Messages with authorized user context | Implement adapter | Developer access, DM permission/scope, user settings, costs and rate limits |
| E-commerce | Playwright against isolated, approved test websites | Mandatory two sites | Different interface structures, authorized scope and stop conditions |

Provider access and pricing may change. Verify the specific app's permission, supported endpoint version, budget and capability before implementation or evaluation. A valid token alone is insufficient to mark a connector operational. The API references below were consulted on 21 December 2026. These are connection designs, not claims that accounts or permissions have been provisioned.

### Common inbound/outbound contract

~~~mermaid
sequenceDiagram
    participant P as Test platform
    participant C as Connector gateway
    participant A as Evidence DB
    participant W as Processing worker
    participant B as Case DB
    P->>C: Authorized inbound event
    C->>C: Verify authentication and scope
    C->>A: Store original and outbox item
    A-->>C: Durable commit
    C-->>P: Acknowledge
    W->>B: Register event and work
    W->>A: Read verified evidence
    W->>B: Commit decision and observations
~~~

The dispatcher later reads the approved action from Case DB, rechecks engagement and platform capability, preserves the outbound intent, calls the connector and stores the receipt/failure. Respond to the same authorized channel. Do not ask an LLM to choose the recipient, URL, account secret, authorization or arbitrary API call.

**Webhook**: a provider makes an HTTP request to notify our server of an event. A public HTTPS endpoint is normally needed. The backend validates the request against provider authentication and configured test accounts before capture. Return success promptly after committing the receipt and pending work, without waiting for the AI.

**Polling**: a scheduled worker requests events through a provider's official endpoint. Maintain an acknowledged cursor or high-water mark, handle pagination and retries, and update the cursor only after durable capture. Use overlap and deduplication where the API lacks a strict cursor. Poll within permitted rate limits.

**API**: a documented interface for receiving events, retrieving permitted history, and sending messages. All provider calls are backend-only, with secret references resolved by authorized connector code.

Proposed Python interface (pseudocode; implement typed results, not fabricated responses):

```python
class Connector(Protocol):
    async def verify_connection(self, connection_id): ...
    async def verify_webhook(self, raw_body, headers): ...
    async def normalize(self, verified_receipt_id): ...
    async def poll(self, connection_id, cursor): ...
    async def permitted_history(self, connection_id, thread_ref, cursor): ...
    async def capabilities(self, connection_id, thread_ref): ...
    async def send(self, authorized_dispatch): ...
    async def delivery_status(self, provider_message_ref): ...
    async def fetch_attachment(self, scoped_artifact_ref): ...
    async def disconnect(self, connection_id): ...
```

Unsupported operations must return a typed UNSUPPORTED/RESTRICTED result. For polling-only connectors, verify_webhook is unsupported. Do not simulate capabilities.

Normalized event (illustrative fixture, not a provider's protocol):

```json
{
  "schema_version": 1,
  "event_id": "evt-demo-001",
  "evidence_id": "evd-demo-001",
  "tenant_id": "test-tenant",
  "case_id": "case-demo-01",
  "engagement_id": "eng-demo-01",
  "environment": "authorized_test",
  "provider": "telegram",
  "connection_id": "tg-test-01",
  "provider_event_key": "update:1234",
  "provider_thread_ref": "test-thread-a",
  "provider_message_ref": "456",
  "kind": "message_received",
  "revision": 1,
  "direction": "inbound",
  "participant_ref": "consenting-participant-a",
  "provider_time": "2026-12-21T10:30:00Z",
  "received_at": "2026-12-21T10:30:02Z",
  "raw_sha256": "<computed-from-original-bytes>",
  "text": "Our contact is shop@example.com.",
  "artifact_refs": []
}
```

Store provider IDs as opaque strings. Namespace by provider, app/account and thread where required. Never use a display name as a stable ID. Model context receives a scoped read view; raw payload, secrets and unrestricted routing identifiers do not enter prompts. Store an immutable origin marker distinguishing participant, bot, investigator and simulation events.

### 6.1 Telegram Bot API (recommended first)

Official documentation: [Bot API](https://core.telegram.org/bots/api), [bot introduction](https://core.telegram.org/bots), [webhook guide](https://core.telegram.org/bots/webhooks).

**Setup:** Create or obtain an evaluation bot through Telegram's supported bot-management flow (@BotFather). Store the token in a server-only secret store. Verify identity using getMe; map it to a test connection. Have an authorized teammate open the bot and initiate a test exchange. Register that test conversation in the case and approve scope.

**Receive:** Choose one supported mode. For local learning, use long polling via getUpdates. Persist update_id before advancing offset. For a hosted demo, configure setWebhook with a dedicated HTTPS endpoint and secret_token; require matching X-Telegram-Bot-Api-Secret-Token header. Do not enable polling and webhook simultaneously. For incoming message events keep the update ID, chat ID, message ID, sender reference and original bytes. Deduplicate the logical update independently of its delivery attempts.

**Send:** Bot API sendMessage, POST to the bot API method using the bot token, with chat_id set from the approved test thread and text set from the validated draft.

```json
{"chat_id":"<approved-test-chat-id>","text":"Thanks for the demo update."}
```

Save returned message ID and API result. A successful send method establishes provider acceptance; do not invent delivered/read receipts. Handle retry-after guidance, expired/revoked tokens and network failures. Use only supported attachment methods with size limits. Maintain local recorded history: a bot does not provide arbitrary personal-account chat history. Never log token-bearing URLs.

**Proof:** Test participant sends a fresh message, backend captures it, AI produces a contextual test reply, participant receives it in Telegram, UI displays the captured records. No message copy/paste.

### 6.2 WhatsApp Business Platform Cloud API (recommended second)

Official documentation: [WhatsApp Business Platform](https://developers.facebook.com/documentation/business-messaging/whatsapp/overview), [Meta webhooks](https://developers.facebook.com/docs/graph-api/webhooks/getting-started/), [WhatsApp Cloud API](https://developers.facebook.com/docs/whatsapp/cloud-api/).

**Setup:** Use organizer-provided credentials or create a permitted Meta developer test app with the WhatsApp product. Select the test WhatsApp Business Account (WABA) and business phone-number ID. Configure consenting recipient numbers as required by the test environment. Verify access-token expiry and possession of the required messaging/management permissions (typically whatsapp_business_messaging and whatsapp_business_management as appropriate). Store app secret, webhook verification token and API token separately.

**Receive:** Register a public HTTPS webhook and subscribe to the WhatsApp Business Account message events. Answer Meta's verification challenge only when its configured verification token matches. For subsequent POSTs verify the X-Hub-Signature-256 HMAC over the exact received bytes with the app secret before parsing. Route by the business phone-number ID, then by the authorized conversation. Parse incoming messages and delivery/status objects separately. Acknowledge after capture.

**Send:** POST https://graph.facebook.com/{version}/{phone-number-id}/messages with server-side Bearer authorization. Use a valid supported version pinned in configuration. For a permitted in-window text response the illustrative body is:

```json
{
  "messaging_product": "whatsapp",
  "to": "<authorized-test-recipient>",
  "type": "text",
  "text": {"body": "Thanks for the demo update."}
}
```

Use a participant-initiated test conversation while the applicable free-form reply window remains open. Outside the window, use only approved template-based mechanisms when both permitted and within scope, or block the action. Do not substitute unofficial WhatsApp Web automation or personal account credential reuse. Evaluate business/messaging policies, test-recipient limits, approved templates, token expiry and any charges. Store returned message reference and supported status webhooks; separate acceptance from delivered/read/failed.

**Proof:** A consenting test recipient sends an actual WhatsApp message, the webhook is verified and recorded, and the recipient sees the permitted AI response on WhatsApp.

### 6.3 Facebook Messenger

Official documentation: [Messenger Platform sending](https://developers.facebook.com/docs/messenger-platform/send-messages/), [Page conversations](https://developers.facebook.com/docs/graph-api/reference/page/conversations), [Meta webhooks](https://developers.facebook.com/docs/graph-api/webhooks/getting-started/).

**Setup:** Use a dedicated test Facebook Page and authorized Meta app connected to it. Obtain the Page access token through the supported login and permission flow. Check pages_messaging and other metadata/read permissions required for webhook subscription and history. Test with app-role/test users where required; obtain review/advanced access before operating outside the development scope.

**Receive:** Subscribe to the supported Page messaging webhook fields, validate verification challenge and signature as in 6.2, distinguish inbound messages from echoes and delivery/read receipts. Record Page-scoped user ID (PSID) and message reference. Map to the approved thread.

**Send:** Use the Send API endpoint POST https://graph.facebook.com/{version}/{page-id}/messages with Page authorization and a recipient PSID resolved from the test conversation.

```json
{"recipient":{"id":"<approved-test-psid>"},"messaging_type":"RESPONSE","message":{"text":"Thanks for the demo update."}}
```

**Constraints:** Standard replies follow permitted messaging windows, generally 24 hours after a qualifying user interaction under the linked documentation. A Page is distinct from arbitrary personal Messenger conversations. Check current message types, permissions, app review and provider caps. Fetch only authorized Page conversation history.

### 6.4 Instagram Direct Messages

Official documentation: [Instagram messaging changelog](https://developers.facebook.com/documentation/business-messaging/instagram-messaging/changelog/), [Instagram platform](https://developers.facebook.com/docs/instagram-platform/).

**Setup:** Choose **Instagram API with Instagram Login** for an authorized professional test account. Configure the Instagram integration in a Meta app, obtain OAuth user authorization and the appropriate permissions (instagram_business_basic and instagram_business_manage_messages). Store a server-side token/refresh lifecycle. This login route does not require a linked Facebook Page. The older Facebook Login route has a different permission and account model; do not mix them.

**Receive:** Subscribe to Instagram messaging webhooks according to the selected integration, apply Meta challenge/signature verification and normalize inbound messages. Preserve Instagram-scoped participant/conversation and message IDs. Participant initiates the approved test exchange.

**Send:** Use the Instagram Login messaging endpoint on graph.instagram.com for the authorized professional account (typically POST /{version}/{ig-user-id}/messages, verify version-specific reference when configuring). The message body identifies the approved recipient ID and message text.

```json
{"recipient":{"id":"<approved-test-instagram-scoped-id>"},"message":{"text":"Thanks for the demo update."}}
```

**Constraints:** Supported professional account, messaging permissions, app-review requirements, user-initiated interaction, messaging windows and limits. It does not authorize reading arbitrary personal Instagram DMs. Use supported history only and mark gaps clearly.

### 6.5 X Direct Messages

Official documentation: [X authentication](https://docs.x.com/fundamentals/authentication/overview), [X direct message endpoint inventory](https://docs.x.com/xdks/python/reference/clients/direct-messages).

**Setup:** Create or obtain an authorized developer project/app and dedicated test user account. Configure OAuth 2.0 Authorization Code with PKCE for user-context authorization. Store access/refresh tokens securely. Request only the supported DM read/write and necessary user scopes; verify the exact current scope requirements, billing access, consent, and DM settings in the developer console. App-only bearer authorization does not establish authority to send DMs as a user.

**Receive:** For the baseline adapter, poll GET /2/dm_events or GET /2/dm_conversations/{id}/dm_events using user-context access and supported pagination/cursors. Record event IDs and match the approved conversation. Use a supported event subscription only when the app actually has it. Preserve coverage limits.

**Send:** For an existing approved test thread, POST /2/dm_conversations/{dm_conversation_id}/messages on the documented X API host, with OAuth user access and text body.

```json
{"text":"Thanks for the demo update."}
```

**Constraints:** DM settings, API access tier, pricing/rate limits and evolving access restrictions. Record real API capability and errors. No automated X posting, arbitrary recipient discovery, scraping private accounts or unsupported access as a workaround.

### 6.6 Controlled e-commerce website connector

This is a different type of connector. The browser worker reads a permitted interface and interacts only with the two approved test sites. Use synthetic stores with real functioning test message exchange.

| Site | Interface | Test variation |
|---|---|---|
| TechNest electronics | Catalogue and floating customer-support chat; separate test seller UI | Rename Chat Now to Contact Seller; reposition widget, change layout and accessible controls |
| StyleCart fashion | Product-detail page, seller contact page and labelled enquiry form; dedicated response inbox | Move contact link, reorder fields and change labels while retaining semantics |

Workflow: validate exact allowed origin and path, open isolated Playwright browser context, discover roles/labels and relevant page descriptions, select from allowed UI actions, verify the authorized objective before submission, capture screenshot/URL/event/time and test reply, emit the normalized event. Use semantic selectors and page context; optional LLM ranks permitted interface candidates, with deterministic validation. Hold any ambiguous submission for review. Stop on CAPTCHA, unsupported authentication, unknown domain, downloads or redirect outside approved scope. Block arbitrary browser tools, local/private network access outside explicitly configured test origins, and financial checkout. Never interact with a live suspected fraudulent store during the student demo.

Do not replace browser adaptation with hardcoded scripts for only two layouts. Demonstrate both communication mechanisms and unseen layout variants against an explicitly authorized fixture suite.

### 6.7 Shared connection configuration, secret handling and status

Example .env.example variables (leave secret values blank; no real tokens in Git, browser code, Markdown, reports or logs).

```dotenv
APP_ENV=authorized_test
EVIDENCE_DATABASE_URL=
CASE_DATABASE_URL=
PUBLIC_HTTPS_BASE_URL=
TELEGRAM_BOT_TOKEN=
TELEGRAM_WEBHOOK_SECRET=
META_APP_SECRET=
META_WEBHOOK_VERIFY_TOKEN=
WHATSAPP_ACCESS_TOKEN=
WHATSAPP_WABA_ID=
WHATSAPP_PHONE_NUMBER_ID=
MESSENGER_PAGE_ID=
MESSENGER_PAGE_TOKEN=
INSTAGRAM_ACCOUNT_ID=
INSTAGRAM_ACCESS_TOKEN=
X_CLIENT_ID=
X_CLIENT_SECRET=
MODEL_PROVIDER=local
MODEL_NAME=
MODEL_BASE_URL=
EXTERNAL_AI_ALLOWED=false
TEST_WEBSITE_ORIGINS=
```

In deployment, store connection-specific secrets via a secret manager and use references in the database. Use separate Meta apps/secrets where appropriate. Keep OAuth refresh tokens per connection, with required revocation and rotation. Pin official API versions and provider base URLs server-side. Never include secrets in LangGraph state.

| Connection state | Meaning |
|---|---|
| MISSING_CREDENTIALS | Required auth material absent |
| PENDING_APPROVAL | External or operator authorization still needed |
| RESTRICTED | Identity may be verified but some required operations are denied |
| CONNECTED | Verified account and scoped operations reachable, with checked-at timestamp |
| VERIFIED_LIVE | Actual permitted receive + AI response + record round trip verified with test participants (separate verification flag) |
| UNSUPPORTED | Function not available for selected connection |
| ERROR | API, networking or authentication error |
| DISCONNECTED | Revoked, stopped or intentionally offline |
| SIMULATED | Fixture-only processing, explicitly separated from live data |

Track per-operation state, test date, token expiry, rate-limit/reset info, last successful inbound/outbound and last known history coverage. A successful identity request is only a connectivity check. A round-trip observation is needed for a live demo claim.

## 7. Backend architecture specification

The following sections retain the previously developed backend design, corrected against the recovered PDF. They include both database schemas, processing contracts, concurrency, security and deployment.

### Two databases, four agents, one case

An investigator should be able to open a claim in a report, see the messages that support it and withdraw a weak observation without changing the original record. That journey determines the database design.

~~~mermaid
flowchart TD
  A["Authorized channel"] --> B["Verify and capture"]
  B --> C["Evidence DB · original bytes"]
  C --> D["Verify receipt and transfer ID"]
  D --> E["Operations and intelligence DB"]
  E --> F["Conversation proposal"]
  E --> G["Extract and commit"]
  F --> H["Policy and dispatch"]
  G --> I["Correlate and review"]
  I --> J["Profile and report"]
~~~

#### Three decisions to settle before coding

1. **Capture first.** Save the received bytes, their digest and a durable work item together. In protected mode, require a verified retention receipt before releasing the work.
2. **Split the work.** Conversation can proceed while extraction runs. Comparison waits for committed observations. Reports pin a complete set of inputs and flag any gaps.
3. **Keep authority in the backend.** A model proposes a reply. An authenticated investigator controls the engagement. A dedicated dispatcher alone can submit the approved action to a channel.

#### The release rule

A case snapshot pins a capture cutoff and lists every eligible event through it. Compare that list with completed transfers, extractions and link revisions. A gap must appear as pending or failed. Never infer completeness from the highest processed sequence alone.

> This plan assumes synthetic data, consenting test participants and approved test accounts and websites. The organizer PDF was recovered and reviewed; section 2 maps its verified requirements. No build, verification or live access is claimed.

### What to borrow from existing assistants

**Use public product behavior as a design reference.** The products’ private databases, models and internal scheduling are unknown. The recommendations below are our own.

| Reference | Publicly documented behavior | CyberTrace implementation |
|---|---|---|
| [OpenAI Dots](https://openai.com/index/introducing-dots/) | Continues tasks between conversations and can request approval. | Persist an objective, outstanding work and pending approvals per engagement. Keep channel histories separate. |
| [OpenAI Skydive](https://openai.com/index/meet-skydive/) | Users watch computer actions and redirect the task in real time. | Stream browser action previews. Allow an investigator to pause before a submission and take control. |
| [Claude Duet](https://claude.com/resources/articles/claude-duet) | Continues background work with connected apps, notifies users and supports browser takeover. | Give reports and reconciliation durable job records. Notify only for blocked jobs, review requests or completed work. |
| [Grok Bot on X](https://help.x.com/en/using-x/about-bot) | The @bot account forwards requests to a connected Grok Bot. | A channel adapter authenticates and routes an event. A separate service determines what the system may do. |

#### Where the analogy ends

A personal assistant usually serves one person across channels. In this project two conversations may belong to different people, even if the same details appear in both. The investigator can see permitted connections. The conversation model sees only its own approved thread.

**Three scopes of memory**

- **Thread** — Recent turns, outstanding questions and a versioned summary tied to message IDs. A new conversation starts clean.
- **Engagement** — Approved objective, participant, platform, test persona, allowed actions, expiry and authorization revision. Only trusted services can change these.
- **Case** — Reviewed observations, open questions, comparison results and report versions. The correlation and reporting services use these through scoped queries.

> Naming assumption — Skydive means OpenAI’s desktop assistant. [Skydive.com](https://www.skydive.com/blog/introducing-skydive/) is a separate cloud-agent product. Its dedicated work environments suggest isolating each browser session.

### Evidence storage and its limits

**Database A · evidence_db** answers “What did our connector receive or submit?” Store the original bytes and SHA-256 together for recovery. Preserve a second verification record under independent control. A hash cannot reconstruct a message, hide its contents or establish who typed it.

| Relation | Key fields and rules |
|---|---|
| capture.receipts | receipt_id, tenant_id, connector_id, received_at_utc, auth_result, raw_bytes, byte_length, sha256, media_type, collector_version. One entry per authenticated delivery within scope. Exclude secret headers. |
| capture.events | event_id, receipt_id, element_path, provider_event_key, kind, message_key, revision, provider_time, case_ref, direction, origin. Map duplicate deliveries to the existing logical event via receipt_events. One receipt may carry multiple events. Edit, deletion and delivery notices remain distinct. |
| capture.artifacts | artifact_id, event_id, kind, bytes or pinned object version, digest, capture_time. Track incomplete attachments explicitly. |
| capture.seals | receipt_id, manifest_id, object_key, version_id, retention_until, verification_time, signing_key_ref. Append results. Never update received bytes. |
| capture.custody | entry_id, actor, action, target_ref, timestamp, purpose, result. Include reads, downloads, transfers and failed verification. Protect a separate copy of the audit trail. |
| transport.outbox | event_id, work_kind, state, lease_until, attempts, next_run. This is mutable delivery bookkeeping in its own schema. Its permissions do not extend to captured data. |

#### Choose an honest protection level

**Local demo.** Restrict writes to insert-only routines, deny application updates, deletes and truncation, encrypt disks and backups, and verify every read against a separately protected manifest. An administrator controlling every copy remains a risk.

**Protected deployment.** Archive original bytes and a signed capture manifest with independent access control. Pin the specific retained object version. Verify retention and signature before processing. Keep keys, backups and trusted manifest copies outside the application administrator’s control. Test a restore.

> [NIST IR 8387](https://nvlpubs.nist.gov/nistpubs/ir/2022/NIST.IR.8387.pdf) discusses independent protection of integrity records. [S3 Object Lock](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html) protects individual versions. A later version can still exist at the same key. Choose and approve retention periods before locking any data.

### Reliable transfer between databases

**A database commit covers only its own database.** If a process writes the original, calls the model and then writes a second database, a crash can leave an original that never enters analysis. Use the [transactional outbox pattern](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/transactional-outbox.html) and a receiving inbox.

#### One message, four transactions

1. **A · Capture.** Authenticate the provider before processing. Resolve the test account and collection scope from trusted configuration. In one transaction, save the original envelope, event references and outbox work. Acknowledge the provider after durable capture. On failure, use supported redelivery or reconciliation. Never wait for the LLM.
2. **A · Seal.** A worker verifies the raw digest and stores an independent manifest. In protected mode it verifies the retained version. Append the receipt and release the corresponding outbox item atomically. A partial archive stays pending. Reconcile external versions before retrying.
3. **B · Accept.** A relay transfers only an event ID, case reference, kind, sequence metadata and digest. In one transaction insert an inbox row, update the thread timeline and enqueue the appropriate jobs. A duplicate inbox key returns the existing result. Acknowledge A only after B commits.
4. **B · Analyze.** The extractor reads verified content through a restricted reader. In one transaction save the validated extraction, all observations, source links and one correlation job. No findings is an explicit completed result. A failure is a separate state.

#### Retries, duplicates and order

| Situation | Required behavior |
|---|---|
| B commits then the relay crashes | Retry the same event ID. The inbox uniqueness constraint suppresses duplicate work. |
| Duplicate webhook or edited text | Preserve delivery receipts. Deduplicate logical events using provider-scoped keys and revision. Investigate conflicting bytes for the same immutable event. |
| Several messages arrive together | Record every event. Serialize decisions per thread. A new turn invalidates earlier drafts. Hold sends when A has newer inbound events than B has processed. |
| One channel is offline | Mark comparison coverage incomplete. Display the last known sync time and outstanding gaps. |

> Every minute in the demo, reconcile eligible A events against B inbox IDs. Repair missing jobs by ID. Alert on old records, failed seals and exhausted retries. Never use identical text alone as a duplicate key.

### The operational and intelligence schema

**Database B · case_db** stores permissions, processing state and interpretations. Use separate PostgreSQL schemas and service roles. An observation can be rebuilt from evidence. Investigator decisions, delivery outcomes and past reports require their own backups.

| Schema and tables | Important fields and constraints |
|---|---|
| control.cases, case_members | tenant_id, case_id, actor_id, role, granted_at, revoked_at. Use composite keys to keep child records inside the same tenant and case. |
| control.engagements, approvals | engagement_id, case_id, test_identity_id, participant_ref, allowed_channel, objective, allowed_actions, expires_at, mode, epoch. Preserve approval histories and revocation reasons. |
| channel.connections, capabilities | provider, account_ref, secret_ref, verified_at, permitted_operations, expires_at, restriction. Store secrets separately. |
| work.inbox, jobs, runs | Unique (tenant_id, event_id) for ingestion. Jobs have a unique work key, status, lease_token, lease_until, attempts and error_code. Record model, prompt, parser and schema versions per run. |
| chat.threads, turns, summaries | thread_id, engagement_id, provider_thread, timeline_version, last_processed_seq. Link turns to A via event_id and digest. Summaries record covered ranges and source IDs. |
| chat.proposals, dispatches | proposal_id, thread_id, based_on_version, epoch, content_digest, expires_at, policy_result. One logical dispatch per action_id. Keep each attempt and external receipt. |
| intel.extractions, observations, sources | extraction_id, event_id, run_id, state, supersedes_id. Observations store type, value, normalized_value, speaker, role, polarity and review state. Sources pin the event and text location. |
| intel.links, link_support, reviews | Canonical ordered account pair, relation_type, revision, supporting and conflicting observation IDs, evidence_group, reviewer, rationale, outcome. |
| reports.snapshots, items, exports | snapshot_id, case_version, input list, rule_version, coverage, review IDs, rendered_file_ref, hash, exported_by. Never silently replace a released version. |
| workflow, audit | Persistent LangGraph checkpoints in a dedicated schema. Use a separate audit journal for authorization, changes and workflow outcomes. |

> Cross-database references are application-verified IDs plus digests. Add indexes for pending jobs, thread sequence and (tenant, case, type, normalized_value). Use separate backup and restore tests for both databases.

### LangGraph execution and memory

**Use three short workflows.** A case may last weeks. An interrupted proposal should leave other messages free to enter the system. Each graph runs in a worker, with a durable Postgres checkpointer in B.

~~~mermaid
flowchart TD
  A["Verified inbound event"] --> B["Inbox and durable jobs"]
  B --> C["Conversation run"]
  B --> D["Extraction run"]
  C --> E["Draft, wait or escalate"]
  E --> F["Review if required"]
  F --> G["Policy and dispatch queue"]
  D --> H["Commit observations"]
  H --> I["Correlate and version links"]
  I --> J["Reviewed case snapshot"]
  J --> K["Report run on demand"]
~~~

#### State to persist

- **Conversation run** — One workflow ID per decision window. Keep a stable application conversation ID across windows. Save event references, timeline version, approval epoch, proposal ID and routing outcome. A review interrupt belongs only to that window.
- **Intelligence run** — One run per event revision and processor version. Extraction ends with a durable commit. A queued continuation correlates the new records against active observations, even when no reply is needed.
- **Report run** — One run per snapshot. Require a completed correlation stage for included observations. Flag unresolved reviews and missing sources. An explicitly partial preview cannot be released as a complete report.

#### Restore without repeating actions

Use an opaque workflow UUID as LangGraph’s thread_id. Store its tenant, case and proposal mapping server-side. Load the recent thread context from B and verified content from A within the node. Keep prompts, secrets and raw messages out of persisted graph state and traces.

> [Checkpoints](https://docs.langchain.com/oss/python/langgraph/persistence) support recovery. An [interrupted node](https://docs.langchain.com/oss/python/langgraph/interrupts) restarts from its beginning on resume. Persist a proposal before interrupting, resume by validated review ID and recheck current authority. Never send inside a replayable node.

### The contracts for the four agents

**The agents share identifiers and validated results.** They can use one model with separate instructions and restricted inputs. Backend code owns the database transactions, permissions, formatting and delivery.

| Agent | Inputs and decision | Validation and failure behavior |
|---|---|---|
| 1 · Conversation | Current inbound turn once, recent ordered turns, summary through an earlier sequence, approved objective and limits. Return draft, wait, escalate or propose_close with reason_code. | Validate schema and content. Bind the draft to the timeline version, recipient and epoch on the server. On timeout, hold automation and alert. |
| 2 · Extraction | Verified inbound text plus narrowly relevant quoted context. Return mentions, typed claims, negation, speaker and exact source ranges. | Check ranges against the recorded text and validate formats. Unclear attribution goes to review. Never invent a missing value. |
| 3 · Intelligence | Newly committed observations, authorized historical observations, exclusions and existing link revisions. Return shared mentions, contradictions or insufficient support. | Deterministic typed comparison first. Optional contextual ranking may prioritize review. Exclude unsupported ownership and cross-case identity claims. |
| 4 · Profiling | Fixed snapshot of observations, decisions, conflicts, unresolved questions and source links. Return a structured account summary linked to observation IDs. | Reject unsupported assertions and mismatched references. Render PDF, CSV and XLSX in code. A verified reference does not prove a sentence is true. |

#### Example conversation output

~~~json
{
  "action": "escalate",
  "reason_code": "OBJECTIVE_CHANGED",
  "source_turn_ids": ["T041", "T042"],
  "draft": null
}
~~~

The investigator sees “Review needed · objective changed.” The engagement can still be ACTIVE while a specific proposal is held. Only the authorized control service can change the engagement mode. Do not let a model return an executable URL, recipient, credential, SQL statement or approval.

> If reply policy requires a check on the latest message, wait for that check before dispatch. The two workflows may run concurrently without granting the reply path permission to skip a prerequisite.

### Pause and takeover under concurrency

**The hard case is a draft that finishes after the investigator clicks Pause.** Treat approval as a revocable version. Every pause, takeover, resume, scope change and termination increases the engagement epoch. No old proposal can become current again.

#### Dispatch protocol for the demo

1. A conversation worker proposes text based on epoch 7 and timeline 42. A backend validator stores the exact target, draft digest and expiry. Any manual edit creates a new revision.
2. The policy service checks engagement scope, account capability, content restrictions, rate limit and any per-action approval. It queues an action with a unique dispatch ID.
3. A dispatcher serializes send starts and control commands per engagement. Use the same per-engagement lock for pause, takeover, timeline invalidation and the final send check. Re-read mode, epoch, timeline, actor, target, expiry and action status.
4. Preserve the exact outbound intent in A before submission. Keep the gate until the bounded handoff completes or becomes uncertain. If a pause is waiting, show PAUSING. Report PAUSED only once the gate closes to new automated starts. Never hold the lock during model inference.
5. Store the provider response or timeout, append outcomes in A through durable transfer and update the UI. Reconcile uncertain attempts by provider reference when supported. With no safe idempotent retry or proof of failure, require operator review.

| Independent field | Example values | Who controls it |
|---|---|---|
| Engagement mode | PENDING, ACTIVE, PAUSED, MANUAL, TERMINATED | Investigator and policy service |
| Processing | CAPTURED, READY, RUNNING, COMPLETE, FAILED | Workers |
| Proposal | DRAFT, NEEDS_REVIEW, ALLOWED, STALE, BLOCKED | Validator and reviewer |
| Transport | QUEUED, SUBMITTING, ACCEPTED, DELIVERED, FAILED, UNKNOWN | Dispatcher and provider receipts |

> A submitted request may arrive after pause. Show it separately. A crashed process can leave a request in doubt. Block new automation for that thread until reconciled. Resume creates a fresh decision. Termination has no automatic exit.

### From a mention to a defensible report

**Worked example · Case C17** uses two consenting accounts, a fictional address and different channels. Matching the characters in two messages is easy. Deciding what each speaker asserted requires context.

| Source | Original text | Structured interpretation |
|---|---|---|
| E41 · Telegram A | “Our contact is shop@example.com.” | Email mention, first-party claim, ownership unverified. |
| E42 · WhatsApp B | “The tutorial uses shop@example.com as an example.” | Email mention, example only. Exclude from ownership support. |
| E43 · WhatsApp B | “Use shop@example.com for our orders.” | New email mention, contact claim, ownership unverified. |

#### Comparison rules

1. Read the verified event via a server-scoped reader. Record the exact substring, zero-based half-open Unicode code point offsets, source field and decoder version. For E41 the address occupies [15, 31) without the display quotes.
2. Normalize by type, preserving the original. Lowercase an email domain and preserve the local part. Never guess a missing phone country code. Keep URL paths and query meaning separate from a domain match.
3. After commit, serialize comparison per case. Look up that type and normalized value within the case. Compare speaker roles and polarity. Group repeated material by source. Exclude system-generated replies as independent corroboration.
4. E41 and E42 support only a shared mention. E41 and E43 support a candidate shared contact claim. Store the two source IDs and ask an investigator to review that specific relationship. No account merge occurs.
5. Exclude E43 in a temporary replay. The shared contact claim loses support. The original three messages and the prior review remain intact. A saved correction creates a new revision and flags affected profiles and reports as stale.

#### What a report may say

> Accounts A and B each supplied shop@example.com as a contact in E41 and E43. E42 uses the address illustratively. Common ownership remains unverified.

Pin the snapshot, evidence versions, support set, exclusions, rule version, reviews and output digest. Reuse the same stored findings for replay. Re-running extraction with a new model is a separate experiment. No replay can dispatch a message.

### Service boundaries and access control

**Start with a modular FastAPI backend.** Use one codebase with separate runtime roles for API, capture, processing and dispatch. The browser runs in an isolated environment. Keep two databases in one local PostgreSQL cluster for the student demo if needed. Shared administrators limit that isolation.

| Component | Allowed access | Denied by design |
|---|---|---|
| Connector and capture | Verify channel, resolve authorized scope, append to A and enqueue work | Arbitrary case search, editing existing evidence |
| Evidence reader | Authorized read by event ID and case, integrity check, minimal view, access log | General model access to originals or storage keys |
| Workflow worker | Scoped reads and validated writes to B, short-lived model calls | Messaging credentials, unrestricted browser or SQL tools |
| Dispatcher | Current approval, allowed endpoint, exact action, secret reference, receipt | Changing authorization or composing the message |
| Browser worker | Dedicated test session, allowlisted sites, limited actions | Private network access beyond explicit test origins, unrestricted downloads, arbitrary navigation |
| Investigator API | Membership-checked views, controls, reviews and exports | Cross-case discovery by supplied IDs, editing source records |

#### Security decisions

- Enforce tenant and case membership on every request, event stream, export, retrieval and resumed job. Use [PostgreSQL row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) with non-owner roles lacking BYPASSRLS. Set scope per transaction. A database owner or superuser needs independent oversight.
- Treat inbound text, documents, screenshots and web pages as untrusted data. Pass typed inputs to restricted tools. Never embed provider tokens in model context. See [OWASP agent guidance](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html).
- Distinguish permission to collect from permission to reply. Pausing replies may leave capture active only under a valid collection grant. Stop or isolate out-of-scope events under the agreed retention policy.
- Use a separate test workspace for simulations. Prevent seeded data from contributing to live findings. Disable external model transmission by default and redact logs, traces and errors.

> Validate every browser redirect and network destination. Fail closed on uncertain controls, authentication barriers or CAPTCHA. Capture submitted forms and receipts as separate events. Never report delivery solely from a click.

### API contracts and deployment choices

**Build the API around investigator actions.** Resolve identity from authenticated sessions or verified channel credentials. A client cannot grant itself case access by sending a case ID.

| Proposed endpoint under /v1 | Contract |
|---|---|
| POST /hooks/{connection} | Verify provider-specific signature or secret. Persist original receipt and events before success. Enforce size limits and configured test scope. |
| POST /cases/{id}/engagements | Store participant, test identity, channel, objective, expiry and allowed actions. Return PENDING and epoch. |
| POST /engagements/{id}/commands | Approve, pause, resume, take over or terminate. Require expected epoch and idempotency key. Return new state or conflict. |
| GET /cases/{id}/events | Authenticated server-sent events with monotonic cursor and reconnect support. Send status and scoped references. |
| POST /proposals/{id}/reviews | Validate reviewer, draft hash, epoch, timeline version and expiry. Persist decision once. Queue resume only if still valid. |
| GET /observations/{id}/source | Return a permitted excerpt, exact location and current integrity check. Block and alert on mismatch. |
| POST /links/{id}/reviews | Pin exact link revision and rationale. Accept, reject or defer the stated relationship. |
| POST /links/{id}/replays | Supply scoped exclusions and a base revision. Return changed support and conflicts with no external effects. |
| POST /cases/{id}/reports | Freeze case revision and coverage. Return a job ID. Publish separately after validation and review. |
| GET /exports/{id} | Recheck membership, record access and return the authorized file with its manifest. |

#### What to run first

Use Python, FastAPI, Pydantic, SQLAlchemy, Alembic, LangGraph and PostgreSQL. Run a small database-backed worker with lease expiry and bounded retries. Use [SKIP LOCKED](https://www.postgresql.org/docs/current/sql-select.html) for claiming queued jobs only. Check lease tokens at commit so an expired worker cannot overwrite newer work.

A model gateway enforces allowed data classes, deadlines, model version and cost limits. Benchmark one model and one browser on the target laptop. Defer Redis, Celery, a vector index and separate graph database until a measured need appears. Never silently switch to an external model.

### Implementation order and release checks

**First milestone · one traceable run.** Start platform access checks immediately. Build one complete path from authorized message to reviewed report, then add channels. Treat the recovered original PDF as the final source for submission criteria.

| Build in this order | Exit test before expanding |
|---|---|
| 1 · Access and scope | Confirm inbound and permitted outbound behavior for two authorized messaging accounts on different platforms. Record missing scopes. Keep fixtures explicitly separate. |
| 2 · Capture and transfer | Replay a duplicate, a batch and an edit. Kill the relay after B commits. Recover one logical event per revision and preserve every authenticated receipt. |
| 3 · Intelligence | Run E41–E43. Verify substrings, exclusion, rule version and report references. Exclude one source and inspect the stale report flag. |
| 4 · Conversation | Send an unexpected change of topic. Pause during inference, resume, then submit an old approval. Expect no stale dispatch. |
| 5 · Browser | Exercise a chat widget and an enquiry form plus unseen layout variants. A blocked redirect must produce a visible stop and zero submissions. |
| 6 · Packaging | Generate PDF, CSV, XLSX and evidence ZIP. Verify the manifest on a different machine. Exercise startup, restore and access denial. |

#### Failures that should block release

- Any unauthorized dispatch, duplicate reply from replay, disclosure across cases, or accepted review after its source version changed.
- A missing message treated as “no match,” a delivery timeout labeled delivered, a failed evidence check included as verified, or a simulated connector shown as live.
- A report promoting a quoted identifier into ownership, a rejected association into a finding, or a shared contact into a conclusion about identity.

#### Measure before claiming success

Track capture-to-analysis time, reply latency at median and 95th percentile, oldest pending job, unknown deliveries, aliasing errors and evidence retrieval failures. Evaluate extraction precision and recall by identifier type. Test negations, copied text, mixed Tamil and English, and repeated claims on held-out cases. Publish sample counts and mistakes alongside results.

> Open decisions include platform credentials, participant authorization, retention owner, independent manifest custody, hardware and allowed model hosting. The plan describes engineering controls. It provides no claim of forensic certification, legal admissibility or production readiness.


## 8. Concrete implementation handoff

### Baseline stack and deployment topology

| Layer | Implementation choice |
|---|---|
| UI | Next.js App Router, TypeScript, Tailwind; React Flow for relationship review; SSE or WebSockets for live case updates |
| API | Python FastAPI, Pydantic, SQLAlchemy, Alembic, HTTP client |
| Orchestration | LangGraph StateGraph with distinct conversation, intelligence and report workflows; persistent PostgreSQL checkpoints |
| DB A | PostgreSQL evidence_db with capture and transport schemas, separate restricted roles |
| DB B | PostgreSQL case_db with control, channel, work, chat, intel, reports, workflow and audit schemas |
| Background | Persistent DB-backed worker with outbox/inbox and leases; automatic retry/reconciliation, bounded concurrency |
| Model | One configurable LLM/provider gateway for all four functions, separate prompts and typed outputs; local model preferred when hardware permits |
| Browser | Isolated Playwright service restricted to two authorized test website origins |
| Protective storage | Local protected files and independent manifest for demo; independently administered, retention-locked object storage if stronger controls are needed |
| Reports | ReportLab or equivalent, standard CSV writer with spreadsheet-injection protection, OpenPyXL for XLSX |
| Deployment | Docker Compose for API, worker, frontend, database and controlled test sites; optional separate model/browser/retention storage services |

Run both logical PostgreSQL DBs in one local instance only as a demo resource-saving choice; use independent credentials/roles and separate connections/transactions. On a lower-RAM machine, use a lightweight client and authorized synthetic hosted model only if enabled. Do not silently move sensitive case data to external model providers. Use per-case limits, timeouts and request budgets.

### Logical codebase layout

```text
cybertrace/
  README.md
  SPECIFICATION.md
  REQUIREMENTS.md
  INTEGRATIONS.md
  LIMITATIONS.md
  TEST_RESULTS.md
  DEMO_GUIDE.md
  .env.example
  compose.yaml
  backend/
    app/
      main.py
      api/                 # cases, control commands, review, evidence, exports, SSE
      auth/                # authenticated sessions, case membership, service roles
      policy/              # engagement scope, epochs, platform capability checks
      connectors/          # base, telegram, whatsapp, messenger, instagram, x, website
      evidence/           # exact-byte capture, digests, seals, custody and verification
      db/                 # separate engines, sessions and data-access repositories
      relay/              # outbox transfer and recovery
      workflows/          # graph definitions, workers, checkpointer, state contracts
      agents/             # conversation, extraction, intelligence, profiling
      intelligence/       # validation, normalizers, versioned relationships, replay
      dispatch/           # approved outbox, provider delivery and reconciliation
      reports/            # frozen snapshots, PDF/CSV/XLSX, manifest
      browser/            # isolated allowed website operations
      observability/      # redacted logs, health, metrics
    migrations/
      evidence/
      case/
    tests/
      unit/
      integration/
      e2e/
  frontend/
    app/
      dashboard/
      cases/
      conversations/
      integrations/
      intelligence/
      evidence/
      reports/
      audit/
    components/
    lib/
  test-websites/
    technest/
    stylecart/
  fixtures/              # synthetic receipts and expected observations only
  scripts/               # migrations, bootstrap, seed, health check, verification
  sample-exports/
```

The exact folders are proposed. Separate database credentials, restricted connector access and versioned contracts are architectural requirements for this design. Do not create hidden mock paths that appear as live.

### Important data-model invariants

- Use UUID application keys, plus unique provider-scoped keys and a revision. Timestamps are UTC; received timestamp and claimed provider timestamp remain separate.
- Two physical databases cannot enforce a cross-DB foreign key. Store event ID and digest in Case DB and validate it against Evidence DB through a restricted reader. Local foreign keys enforce case/tenant ownership of joins.
- Record capture delivery ID, event ID and provider logical message ID separately. A single webhook may contain several events and duplicate deliveries. Edits append revisions instead of rewriting the original.
- A completed extraction can contain zero observations. Failed or pending computation is a separate state. Correlation consumes validated committed versions only. Compare across cases only when access and comparison purpose are explicitly approved.
- Use deterministic rule versions for correlation and record each supporting or conflicting source. Semantic similarity is a weak review signal, not a probability of shared identity. Do not infer gold-standard suspect identity from synthetic or actual identifiers.
- Enforce uniqueness of event transfer, work item, extraction/rule version and logical outbound action. Never equate model retries with permission to send again.
- Treat source messages, screenshot OCR, page text and LLM outputs as untrusted content. Schema validation and source-span verification are mandatory.
- Keep reports versioned, tied to exact input cutoff and review revisions, with stale markers when relevant observations or approvals change.

### Failure acceptance matrix

| Test | Expected outcome |
|---|---|
| Replay same webhook | Every authorized delivery recorded where needed; one logical event and no duplicate response |
| Crash after capture, before second DB | Outbox remains pending and transfers after recovery |
| Crash after second DB commit, before ack | Same inbox ID recognized; no duplicate logical work |
| Invalid webhook signature or unknown test account | Deny/record scoped security event; no ordinary case processing |
| LLM unavailable, malformed response, timeout | Original evidence retained; work visibly held or failed; no unsafe send |
| Pause while model is generating | Old approval epoch invalid; no new request submitted after pause acknowledgement; earlier in-flight attempts distinct |
| New message while draft pending | Draft based on old observed timeline invalidated; check newest durable capture before dispatch |
| Network timeout after send attempt | UNKNOWN; reconcile before retransmission, prevent duplicates |
| Member requests another case or exports another tenant | Access denied and audited |
| Repeated/copied/shared email | Shared mention only unless context supports a narrower claim; source shown |
| Negated claim / quoted example | No ownership claim created; uncertainty preserved |
| Altered evidence file | Integrity check fails; abort verified export and notify investigator |
| Changed authorized website layout | Adapt using permitted elements; report uncertain interaction without unsafe submission |
| CAPTCHA, login wall or disallowed redirect | Stop visibly without bypass |
| Report requested before extraction finishes | Pending/failed sources displayed; no falsely complete final report |
| Export CSV with formula-like data | Preserve raw original separately, safely escape spreadsheet cells |
| No live provider credentials | Status explicitly MISSING_CREDENTIALS; simulations stay in separate fixture workspace |

### Suggested evaluation metrics (our targets; not official scores)

Measure event capture and end-to-end reply latency (median and p95), extraction precision/recall by type on labelled synthetic samples, valid source-reference rate, duplicate logical-event/reply rate, blocked unauthorized actions, post-pause dispatches, hash mismatch detection, layout adaptation and actual export validity. Initial engineering targets: 100% valid evidence links, zero unauthorized sends and duplicate replies in defined tests, every known tampering fixture detected, and 95% precision / 90% recall on a clearly described held-out extraction dataset. Record achieved values only after test execution. Do not market them as current results.

## 9. Final build instructions for a coding assistant

1. Read this document end to end and the organizer PDF in the source folder. If the PDF changes, update the requirement mapping. Preserve the scope and all guardrails from section 3. Use the requirement IDs R01–R19 as traceability keys.
2. Start with access/capability validation for the intended live channels and test websites. Build local fixtures in parallel so missing credentials do not halt independent work. Record the real blocking requirement and never fabricate an integration.
3. Implement one fully working vertical slice: authenticated case and engagement, authorized test event, verified evidence capture, two-database transfer, typed extraction and comparison, investigator review and report export. Add the conversation workflow and dispatcher with pause/recovery tests before enabling live test submissions.
4. Integrate the first and second approved messaging channels, then the two controlled websites. Implement the remaining connector adapters with honest support/capability reporting.
5. Add frontend views for the actual persisted data: overview, cases, integrations, conversations, agent/job state, intelligence graph and evidence, profiles, reports and audit. Connect every core action to an API. Show live versus simulation clearly. No fake metrics or nonfunctional controls.
6. Use migrations, an example environment, a deterministic seed/reset process that only touches test data, and reproducible run/test instructions. Credentials never belong in source.
7. Execute unit, integration, crash/retry, security, browser and live test-account round-trip tests where authorized and available. Fix failures and document actual results. Do not represent untested code as working.
8. Produce the official nine submission deliverables and a requirement-by-requirement status matrix. Use NOT_STARTED, IMPLEMENTED, TESTED_LOCAL, VERIFIED_LIVE, BLOCKED or INCOMPLETE as appropriate. Include evidence references or test output for each claimed verified result.

**Completion criterion:** A reviewer can follow a real consenting test message from its provider to the evidence store, observe a permitted adaptive AI reply, inspect validated observations and a candidate cross-platform association, pause or take over, review the association, and export the traceable report and original records. Two messaging channels and two different test website layouts are demonstrated. Remaining integrations are implemented and documented with actual limitations. No conclusion of guilt or identity is inferred from an unverified claim.

## 10. References and decisions still open

### Sources

- [Organizer problem statements folder](https://drive.google.com/drive/folders/1Cn_WnMkIEnHpegf3_R2QILqcmnFEIJ88) — the 12-page PS3 PDF is the primary requirements source.
- [Telegram Bot API](https://core.telegram.org/bots/api)
- [WhatsApp Business Platform](https://developers.facebook.com/documentation/business-messaging/whatsapp/overview)
- [Messenger Send API overview](https://developers.facebook.com/docs/messenger-platform/send-messages/)
- [Instagram messaging changelog](https://developers.facebook.com/documentation/business-messaging/instagram-messaging/changelog/)
- [Meta webhook authentication](https://developers.facebook.com/docs/graph-api/webhooks/getting-started/)
- [X API authentication](https://docs.x.com/fundamentals/authentication/overview), [DM endpoint inventory](https://docs.x.com/xdks/python/reference/clients/direct-messages)
- [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence), [interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [Transactional outbox pattern](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/transactional-outbox.html)
- [PostgreSQL row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html)
- [NIST digital evidence preservation guidance](https://nvlpubs.nist.gov/nistpubs/ir/2022/NIST.IR.8387.pdf), [S3 Object Lock](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html)
- [OWASP AI agent security guidance](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html)

The product comparisons in section 7 link to official public descriptions of Dots, OpenAI Skydive, Claude Duet and Grok Bot. They inform design patterns and do not establish their actual private implementation.

### Open decisions

| Decision | Owner / dependency |
|---|---|
| Confirm abstract format and evaluation arrangements | Organizer |
| Confirm test credentials and two supported live platforms; determine available remaining connector permissions | Organizer and team |
| Choose API hosting/public HTTPS callback URL | Team |
| Confirm demo hardware, model provider and inference budget | Team |
| Select protected storage administrator, integrity manifest custody and authorized retention period | Team/authorized evaluator |
| Confirm test participant authorization and two test website scopes | Team/authorized evaluator |
| Obtain actual test outputs for every requirement | Engineering team |

End of specification.
