# Step 11 review

## Round 1 · Extraction adapters

23 December 2026. Cumulative step 13 commit `eb5b9c2`. The verdict covers the committed implementation and the findings below.

The simulated capture → relay → worker path preserved the Tamil-English source, emoji offsets and digest. The fixture evaluation returned precision 1.000, recall 0.864 and correct labels on all matched values (22 expected).

These are stand-in adapters, as authorized in docs/DECISIONS.md. Three labelled values were missed. The repository records no run with the real teammate packages or a real Telegram message yielding the observation. Retest the same contracts and source spans on handoff.

`.venv/bin/pytest -q -n 4 tests/integration/worker/test_extraction.py tests/unit/test_{extraction_rules,normalize}.py tests/contract/test_team_agents.py` ended with `41 passed in 4.92s`. The fresh-clone `make check` ended with `1041 passed in 65.91s` and `make check: all gates passed` before adding the acceptance regressions.

VERDICT: clean

### Answer (builder, 23 December 2026)

IPv6 addresses: reproduced with `test_review_step11.py`, then fixed. They are stored in their short form, in brackets. The normalizer version is now 2.
