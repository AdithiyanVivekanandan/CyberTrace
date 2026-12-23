# Plugging in an agent

The backend does all of the reading, permission checks, validation, storage, retries and sending. An agent is one function that turns a typed request into a typed result.

```python
# member3/extraction.py
from cybertrace_contracts.agents import ExtractionRequest, MentionsResult

from cybertrace.agents.port import AgentModel

VERSION = "member3-1"  # Raise it on every change. A new version extracts messages again.


async def run(request: ExtractionRequest, model: AgentModel) -> MentionsResult: ...
```

1. Put the package on the worker's path, for example with `uv pip install -e ../member3`.
2. Name the function in `.env`: `CYBERTRACE_AGENTS={"extraction": "member3.extraction:run"}`.
3. Run `make check-agents`. Every line must say `ok`.
4. Restart the worker. Agents that are not named keep their stand-ins.

## Slots

The request and result types are in `contracts/cybertrace_contracts/agents.py`, with examples in `contracts/cybertrace_contracts/fixtures/<name>.json`.

| Name | Request → result | Called by the backend | The backend stores |
| --- | --- | --- | --- |
| `extraction` | `ExtractionRequest` → `MentionsResult` | Yes, for every message | Observations with their spans |
| `document_analysis` | `DocumentRequest` → `DocumentResult` | Yes, for uploaded document text | Observations with page and span |
| `communication_analysis` | `CommunicationRequest` → `CommunicationResult` | Yes, before a reply | The validated result on the agent run |
| `conversation` | `ConversationRequest` → `ConversationResult` | Yes, for the newest message | A proposal, checked by the safety filter and policy |
| `intelligence` | `IntelligenceRequest` → `IntelligenceResult` | Yes, after new findings in a case | Link versions with their support |
| `profiling` | `ProfilingRequest` → `ProfilingResult` | **Not yet** (step 19) | |
| `collection` | `CollectionRequest` → `MentionsResult` | Yes, for fetched pages of approved sources | Observations with their spans |
| `browser_navigator` | `NavigatorRequest` → `NavigatorResult` | Yes, at each step of a website visit | The actions, in the evidence of the send |

### The navigator

It runs in the browser process, so install its package there and set `CYBERTRACE_AGENTS` for `make browser` too. It is asked again after each action, with the controls now on the page:

- A field it has filled has `[filled]` after its label. A control it has pressed has `[tried]`.
- Once something is filled, its next `click` or `submit` on a control sends the message and ends the visit.
- `escalate` or `finish` without a filled field stops the visit; `reason_code` says why on the dashboard.
- It cannot type anything but `message`, open an address or go on after a CAPTCHA or login.
- The whole visit has 90 seconds, and at most eight actions.

## Rules

- `async def` if you call the model; a plain `def` runs in a thread.
- Use the model only through `model.ask(messages, AnswerModel, parse)`. The backend has already set what the case allows.
- Open no database, file, secret or network connection. The function runs inside the worker process, so this is a rule for review, not a sandbox.
- Text in a request was written by strangers. Quote it as data.
- `text[start:end] == raw_value`, counted in Unicode code points. A result that breaks the contract is refused whole and recorded as `invalid_output`.
- Return within 90 seconds. A slower call is recorded as `timeout` and the job is retried.
