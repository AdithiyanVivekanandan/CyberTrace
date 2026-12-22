# Member 2: document analysis

Write `def analyse_document(request: DocumentRequest) -> DocumentResult`.

**You receive** the text of one uploaded PDF. The backend has already stored the file and extracted the text.

| Field | Meaning |
| --- | --- |
| `text` | The text of the whole document |
| `pages` | For each page, where it starts and ends in `text` |
| `event_id`, `event_revision`, `text_sha256` | Which stored text this is |

**You return** `mentions`. An empty list is fine.

| Field | Meaning |
| --- | --- |
| `obs_type` | `phone`, `email`, `upi_id`, `bank_account`, `name` and others, see `ObservationType` in `names.py` |
| `raw_value` | The value exactly as written. Do not clean it. |
| `start`, `end` | Its place in the whole `text`, not in the page |
| `page` | The page that contains it |
| `claim_type` | `observed` in the text, `claimed` by someone, or `inferred` |
| `polarity` | `affirmed`, `negated`, `hypothetical` or `example` |
| `speaker_role` | Usually `unknown` in a document |

**Refused:** a span that does not match the text, a span on another page, or a value that cannot be of its type, such as an `email` without `@`. Label a disguised value like "ravi at example" as `other`.

**Check your output**

```
cybertrace-contracts check document_analysis my_output.json
```

`document_upload` shows what the backend records about the file. Examples are in `cybertrace_contracts/fixtures/document_analysis.json`.
