# Step 20 review

## Round 1 · Branch-tip review, steps 01–21

Reviewed branch `step-20-sealing-backup-and-restore` at `6fc1ae9a01853223da65324667218ac49c8379b6`.

### Sealing, backup and restore

Checked changed, removed, cut and reordered test records, concurrent sealing, restore into a clean container and relay catch-up.

P0 • Restore leaves approved drafts eligible to be queued again. scripts/restore.sh:22 cancels existing QUEUED dispatch rows but leaves ALLOWED proposals that had not yet received a dispatch row when the backup was taken. A disposable restore preserved that status (tests/integration/test_review_step20.py); the dispatcher normally queues these proposals. No message was sent in the probe. Invalidate approvals and pending-send state atomically on restore and require fresh review. The independent disk and nightly cron are runbook/operator acceptance, still unverified.

`make check` is still pending for this branch.

Regression run `uv run --no-sync pytest -q --tb=line tests/integration/test_review_step20.py` ended with `1 failed in 10.09s`.
- `tests/integration/test_review_step20.py::test_restore_does_not_keep_a_previously_approved_draft_sendable
1`

The later tracked working-tree patch passed this initial regression in a disposable checkout. The follow-up run ended with 5 passed, 2 failed in 8.39s. The two remaining failures were CI workflow presence and profile-run membership. These working-tree changes were uncommitted at snapshot time.

VERDICT: verification pending
