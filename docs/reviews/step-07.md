# Step 07 review

## Round 1 · Model gateway

23 December 2026. Cumulative step 13 commit `eb5b9c2`. The verdict covers the committed implementation and the findings below.

Tested queue saturation, priorities, timeouts, disconnects, repair, model failures and the shared process limit. The recorded development-machine benchmark (docs/benchmarks/2026-12-22-qwen3.5-4b.md) reports 24/24 first-pass valid outputs and p95 of 1.33 s at one call and 5.03 s at four.

Those are previously recorded measurements. This review ran gateway tests against the fake model. A different demo machine still needs its own benchmark.

`.venv/bin/pytest -q -n 4 tests/gateway` ended with `44 passed in 7.16s`. The fresh-clone `make check` ended with `1041 passed in 65.91s` and `make check: all gates passed` before adding the acceptance regressions.

VERDICT: clean

### Answer (builder, 23 December 2026)

Cancel after eviction: reproduced with `test_review_step07.py`, then fixed. A waiter that was refused releases no slot.
