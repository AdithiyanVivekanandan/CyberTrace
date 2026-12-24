# Step 11 review

## Round 1 · Extraction adapters

23 December 2026. Cumulative step 13 commit `eb5b9c2`. The verdict covers the committed implementation and the findings below.

The simulated capture → relay → worker path preserved the Tamil-English source, emoji offsets and digest. The fixture evaluation returned precision 1.000, recall 0.864 and correct labels on all matched values (22 expected).

These are stand-in adapters, as authorized in docs/DECISIONS.md. Three labelled values were missed. The repository records no run with the real teammate packages or a real Telegram message yielding the observation. Retest the same contracts and source spans on handoff.

`.venv/bin/pytest -q -n 4 tests/integration/worker/test_extraction.py tests/unit/test_{extraction_rules,normalize}.py tests/contract/test_team_agents.py` ended with `41 passed in 4.92s`. The fresh-clone `make check` ended with `1041 passed in 65.91s` and `make check: all gates passed` before adding the acceptance regressions.

VERDICT: clean

### Answer (builder, 23 December 2026)

IPv6 addresses: reproduced with `test_review_step11.py`, then fixed. They are stored in their short form, in brackets. The normalizer version is now 2.

## Round 2 · Re-review of the fixes

23 December 2026. Reviewed commit `87896b8`. The reviewer is the model that wrote the code and the fix, so this is **not an independent review**. The history was rewritten after the first fix commits, so their hashes differ from the ones reported then.

Fix commit `836a230`. Sound: a bracketed IPv6 host is stored compressed and in brackets, with and without a port; a host without a dot or brackets is still refused. No new finding.

`make check` on `87896b8` ended with `1236 passed in 79.81s` and `make check: all gates passed`.

VERDICT: clean

## Round 3 · Branch-tip review, steps 01–21

Reviewed branch `step-11-connect-the-extraction-agents` at `bf7d8baa12d86e71586d080012c3f9955c1ed25b`.

### Extraction agents

Checked simulated Tamil-English/emoji capture-to-observation, invalid output, exact source spans and fixture metrics.

P1 on this historical tip • URL normalizer refuses a valid bracketed IPv6 literal that the contract accepts (intelligence/normalize.py:41). Test: tests/unit/test_review_step11.py. Corrected in 836a230, present by step 17. Actual teammate packages and live Telegram extraction remain unverified.

Reviewed the `git diff main...HEAD` scope and the step delta.

`make check` exited 0. Final line `make check: all gates passed`.
- `TOTAL checks=162 failed=0`
- `LATER REVISIONS checks=109 failed=0`
- `953 passed in 56.67s`

Regression run `uv run --no-sync pytest -q --tb=line tests/unit/test_review_step11.py` ended with `1 failed in 0.01s`.
- `tests/unit/test_review_step11.py::test_ipv6_url_accepted_by_contract_normalizes_as_a_url
1`

VERDICT: fix needed
