# Member 3: extraction, communication analysis and collection

| Function | You receive | You return |
| --- | --- | --- |
| `extract(ExtractionRequest) -> MentionsResult` | One message, who wrote it, and earlier turns for context | Values found in `text` |
| `collect(CollectionRequest) -> MentionsResult` | The stored text of one approved page | Values found in `text` |
| `analyse_communication(CommunicationRequest) -> CommunicationResult` | The turns of one conversation | Patterns such as `urgency`, each citing turns |

**A mention** has `obs_type`, `raw_value` exactly as written, `start` and `end` in `text`, and three labels:

| Label | Example |
| --- | --- |
| `claim_type` | "My number is …" is `claimed` |
| `polarity` | "That is not my number" is `negated`. "Suppose you pay to …" is `hypothetical`. |
| `speaker_role` | A forwarded message is `quoted_third_party` |

Take mentions only from `text`, never from `context`. Do not fix or complete a value. An empty list is fine.

**A pattern** has `pattern`, a short `explanation`, and `source_turn_ids` from the request.

**Refused:** a span that does not match, a value that cannot be of its type, a turn ID you were not given, or an explanation that claims identity or ownership. An `email` needs `@`, for example. Label a disguised value like "ravi at example" as `other`.

You never fetch a page yourself. The backend fetches approved sources and gives you the text.

**Check your output**

```
cybertrace-contracts check extraction my_output.json
cybertrace-contracts check collection my_output.json
cybertrace-contracts check communication_analysis my_output.json
```

Examples are in `cybertrace_contracts/fixtures/`, with Tamil, Tamil-English and emoji before the value.
