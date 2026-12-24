# Step 09 review

## Round 1 · Relay and evidence reader

23 December 2026. Cumulative step 13 commit `eb5b9c2`. The verdict covers the committed implementation and the findings below.

Tested IT4 process kills on both sides of the commit gap, replay, two relays contending, routing and edits, digest mismatch, custody and alerts.

The recovery sweep reads the event IDs in pages. Throughput on a large evidence database was not measured.

`.venv/bin/pytest -q -n 4 tests/integration/relay` ended with `41 passed in 8.54s`. The fresh-clone `make check` ended with `1041 passed in 65.91s` and `make check: all gates passed` before adding the acceptance regressions.

VERDICT: clean

## Round 2 · Branch-tip review, steps 01–21

Reviewed branch `step-09-relay-and-evidence-reader` at `8e610dd4edfbf7b36c424f631658cb7063f2f1c2`.

### Relay and evidence reader

Checked recorded process kills on both sides of the commit gap, duplicate work, latest edits, deletion cases, digest/custody handling and sweep.

PROGRESS.md records one prior post-commit crash-test failure without its error. Do not count it as a confirmed defect. Large backlog sweep capacity remains unmeasured.

`git diff main...HEAD` was empty because the branch tip is already contained in the current main. Reviewed the historical step delta as well.

`make check` exited 0. Final line `make check: all gates passed`.
- `TOTAL checks=162 failed=0`
- `LATER REVISIONS checks=109 failed=0`
- `906 passed in 58.21s`

VERDICT: clean
