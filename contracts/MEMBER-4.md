# Member 4: correlation and frontend

## Correlation agent
Write `def correlate(request: IntelligenceRequest) -> IntelligenceResult`.

**You receive** stored observations, each with its account. **You return** `relations`, or an empty list if nothing is supported.

| Field | Meaning |
| --- | --- |
| `account_a`, `account_b` | The two accounts. They may be equal only for a `contradiction`. |
| `relation_type` | See `RelationType` in `names.py`. No type means "same person". |
| `strength` | `exact`, `contextual` or `weak`. `weak` only for similarities and shared mentions. |
| `observation_ids` | At least one observation of each account |
| `explanation` | Why a person should look at this. Never ownership or identity. |

```
cybertrace-contracts check intelligence my_output.json
```

## Frontend
- **Errors** always look like `error_response`. Use `code` in your logic and show `message`.
- **Live updates** look like `live_update`. `event_type` decides the shape of `payload`, which holds only IDs and states. Read the rest over REST. If `seq` jumps, load everything again.
- **Status names** are the lists in `names.py`, also in the JSON Schemas.
- Show a badge on everything with `environment: "simulated"`.
- Highlighting: `start` and `end` are code points. In JavaScript use `Array.from(text).slice(start, end).join("")`.
- A dispatch in `UNKNOWN` may have been sent. In `PAUSING`, one last send may still land.

The fixtures in `cybertrace_contracts/fixtures/` can feed your screens now. The mock server comes in step 06.
