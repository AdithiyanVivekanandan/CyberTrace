# Step 21 review

## Round 1 · Branch-tip review, steps 01–21

Reviewed branch `step-21-whole-system-audit-and-failure-drills` at `beca779d67eb915f74dc9c18703c36852dc9dfda`.

### Whole-system acceptance

Ran the existing simulated demonstrations and destructive-recovery drills only on throwaway services.

P1 • Recovery checks can pass with dead-lettered jobs. tests/drills/failures.py:26–44 checks only selected nonterminal states. The new tests/unit/test_review_step21.py caught a successful settle with a terminal job failure. Compare expected job outcomes and fail explicitly on unexpected failed or dead-lettered work. The soak uses this same check. P1 • The tracked step 21 snapshot has no implemented organizer-clause/code/test/status matrix; the existing section in the specification is a design mapping. PROGRESS.md stops at step 20. P1 • Committed make demo printed a successful partial_preview with five digests. It cannot establish final release. Demonstration 2 uses a scripted model and checks an expected reply (the uncommitted variant checks for any new draft); neither proves real-model adaptive autonomy. IT11 remains open, and the restore P0 prevents step 21’s no-open-P0/P1 criterion from being met.

`make check` is still pending for this branch.

Regression run `uv run --no-sync pytest -q --tb=line tests/unit/test_review_step21.py` ended with `1 failed in 1.13s`.
- `tests/unit/test_review_step21.py::test_drill_settle_rejects_a_terminal_job_failure
1`

`make demo` on the committed tip ended with “All six demonstrations passed, with simulated platforms.” Demonstration 6 logged “partial_preview report: 5 files, every digest matches.” The tracked edits captured at review start separately produced a final report with five matching digests.

`make drills` on the committed tip ended with “All drills passed.” It restarted all ten stack processes, restarted PostgreSQL, recovered with the model unavailable, exercised an unwritable checkpoint and a full database disk, and recorded UNKNOWN after a simulated interrupted send. The old settle assertion still misses terminal failures, as shown by the regression above.

The requirements matrix appeared as untracked docs/requirements.md during review. It covers much of B–E, leaves IT11 explicitly open, and points its drills and soak status to PROGRESS.md, which has no step 21 results. It does not yet list every F submission clause. The original two-hour soak is in progress.

The later tracked working-tree patch passed this initial regression in a disposable checkout. The follow-up run ended with 5 passed, 2 failed in 8.39s. The two remaining failures were CI workflow presence and profile-run membership. These working-tree changes were uncommitted at snapshot time.

VERDICT: verification pending
