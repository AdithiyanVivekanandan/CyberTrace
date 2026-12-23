# Step 09 review

## Round 1 · Relay and evidence reader

23 December 2026. Cumulative step 13 commit `eb5b9c2`. The verdict covers the committed implementation and the findings below.

Tested IT4 process kills on both sides of the commit gap, replay, two relays contending, routing and edits, digest mismatch, custody and alerts.

The recovery sweep reads the event IDs in pages. Throughput on a large evidence database was not measured.

`.venv/bin/pytest -q -n 4 tests/integration/relay` ended with `41 passed in 8.54s`. The fresh-clone `make check` ended with `1041 passed in 65.91s` and `make check: all gates passed` before adding the acceptance regressions.

VERDICT: clean
