# Step 18 review

## Round 1 · Branch-tip review, steps 01–21

Reviewed branch `step-18-correlation-and-cross-case-matches` at `17cc0a065aec79371fa089e4b11d692100190597`.

### Correlation and cross-case matches

Checked shared UPI exact link, distinct weak hint, rejection, repeat/no-op and access coverage from step 17.

P1 • Stale model output can become a two-account link backed by one account only. At intelligence/correlate.py:102–108, dropped observations are intersected out but the original pair survives as long as one citation remains. An in-memory contract-valid result with one removed citation still emitted a Candidate (tests/unit/test_review_step18.py). Revalidate evidence for each account after reading current state. The two-platform acceptance and two concurrent extraction completions are unproved; the fixture uses two simulated connections and drains jobs serially. The model runs before deterministic matching (correlate.py:135), contrary to the order in the step prompt.

Reviewed the `git diff main...HEAD` scope and the step delta.

`make check` is still pending for this branch.

Regression run `uv run --no-sync pytest -q --tb=line tests/unit/test_review_step18.py` ended with `1 failed in 0.22s`.
- `tests/unit/test_review_step18.py::test_agent_link_is_withheld_when_one_accounts_citation_is_gone
1`

The later tracked working-tree patch passed this initial regression in a disposable checkout. The follow-up run ended with 5 passed, 2 failed in 8.39s. The two remaining failures were CI workflow presence and profile-run membership. These working-tree changes were uncommitted at snapshot time.

The added `tests/integration/worker/test_review_step18.py::test_two_concurrent_extractions_make_one_exact_link` passed in 2.46s on the newer working snapshot. Two real workers entered the extraction agent together using a barrier, then both completed and left one exact link. This supplies the missing concurrency evidence for that snapshot. The two-live-platform demonstration remains outstanding.

VERDICT: verification pending
