# Safety task: a second check of every draft

Branch `safety-second-check`, from step 16. No contract change and no migration.

- `domains/conversations/judge.py`: one model call of the backend's own, through the gateway, after the
  rule filter. It answers `allow`, `review` or `block` with a category from a fixed list.
- `policy.stricter` takes the stricter of the two verdicts, so the model cannot free a draft.
- A draft the filter already blocked is not sent to it: nothing could change.
- A timeout, any error, a cut-off or an answer that is not exactly as asked gives `NEEDS_REVIEW`. No retry.
- The call is made with no transaction open, under the job's heartbeat. The verdict, its reasons and the
  judge's model name are stored with the proposal.
- `AUTO_SEND` stays off.
- Its instructions come from the safety rules. They are not tuned on the 15 known paraphrases, which are
  only scored (`make evaluate-judge`).

Tests: `tests/unit/test_judge.py`, `tests/integration/worker/test_conversation.py`.
