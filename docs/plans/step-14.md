# Step 14 plan: second live platform and the other connectors

Branch `step-14-second-live-platform-and-the-other-connectors`, from step 17.
API facts were read from the official documentation on 2026-12-23. What could not be read is listed in `docs/connectors/`.

## Scope

WhatsApp Cloud API, Messenger, Instagram and X connectors, all tested with fixtures and all NOT LIVE (no accounts here).
No contract change. No frontend or agent code.

## Files

| File | Change |
|---|---|
| `connectors/base.py` | `PlatformError`, one bounded HTTP call, one mapping from errors to send results, `challenge` and `reply_window` on `Connector` |
| `connectors/telegram.py` | use the shared call |
| `connectors/meta.py` | signature, challenge and calls shared by the three Meta platforms |
| `connectors/whatsapp.py`, `messenger.py`, `instagram.py`, `x.py` | parse and send |
| `connectors/registry.py` | opens all six; needs the account reference |
| `capture/app.py`, `service.py`, `repo.py` | `GET /hooks/{id}`; status events stored with direction `none`; 3 MB body limit (WhatsApp documents 3 MB) |
| `relay/service.py`, `repo.py` | apply delivery statuses |
| `dispatcher/service.py`, `repo.py` | reply window |
| `domains/connections/` | `GET /connections/{id}` with the recorded checks |
| `admin.py` | `verify-live <connection_id>` |
| `migrations/case` 0010, `migrations/evidence` 0006 | below |
| `docs/connectors/*.md`, `docs/OWNER-TODO.md`, `docs/PROGRESS.md`, `docs/DECISIONS.md`, `openapi.json` | |

## Migrations

- case 0010: `control.resolve_connection` also returns `account_ref`. Without it capture cannot tell that a delivery
  is for another number or page of the same app, and would file it under this connection.
  `ct_relay` may insert `chat.delivery_events` and update `chat.dispatches(status)`; the dispatch trigger limits the moves.
- evidence 0006: `ct_relay` may read `provider_event_id` (it carries the status); `ct_capture` (the dispatcher's
  evidence login) may read `provider_time` (for the reply window).

## Transaction boundaries

- Webhook: unchanged. One case transaction to route all elements, one evidence transaction to store them.
- Status: the relay's case transaction takes the engagement lock, the same lock `finish` takes. If no dispatch has the
  message ID and a send on that thread is still `SUBMITTING`, the event fails with `SEND_NOT_FINISHED` and the outbox
  retries it. Otherwise it is applied, or recorded and ignored.
- Reply window: read in evidence_db inside `prepare`, under the engagement lock, before the intent is written.
- `verify-live`: the platform is asked with no transaction open, then one transaction writes the run and the date.

## Failure cases and tests

| Case | Behaviour | Test |
|---|---|---|
| Several messages, several threads in one delivery | each routed alone; others become digest-only rejections | capture |
| Delivery for another number, page or account | rejected, nothing of it stored | capture |
| Our own echo | rejected, no turn | suite |
| Status before the send returns | retried until the send is recorded | relay |
| Statuses out of order, repeated, after a failure | only allowed moves; never backwards | relay |
| Reply window closed, or no inbound message at all | dispatch canceled, `REPLY_WINDOW_CLOSED` | dispatcher |
| Delayed delivery of an old message | window counts from the message's time | dispatcher |
| Instagram text over 1000 bytes | refused before the call | suite |
| Timeout or 5xx | `unknown`, never resent | suite |
| 4xx, 429, not reached, no token | `failed` | suite |
| Challenge with a wrong token or an odd CRC token | refused | suite, capture |
| Fixtures | never set `verified_live_at`; `verify-live` refuses a non-official address | admin |

The suite in `tests/unit/test_connector_suite.py` runs the same checks on all six connectors.

## Choices and unclear points

- `verified_live_at` is set only by the operator's `verify-live`, which needs the official address, a working
  credential for that account, and on one thread a received message followed by a send the platform accepted.
- The thread of a WhatsApp user is the phone number, or the business-scoped ID when Meta leaves the number out.
- Messenger documents the token in the query string. We send it as a Bearer header, which WhatsApp and Instagram
  document, so it cannot reach a log. To confirm on the first live call.
- The Instagram message JSON and the X direct message JSON were read only as descriptions, not as samples.
  Their parsers are strict and refuse anything else.
- IT11 cannot run: no second platform account. PROGRESS.md and OWNER-TODO.md will say what is missing.
