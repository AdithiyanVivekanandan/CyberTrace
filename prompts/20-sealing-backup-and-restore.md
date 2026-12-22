# Step 20: Sealing, backup and restore

Risk: critical. Planned dates: 17 to 18 Jan. Branch: `step-20-sealing-backup-and-restore`

**Read first:** 01 sections 6, 16; 02 section 9. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
Tampering is detected, and a lost machine is recoverable.

## Build
- The seal worker with checkpoints written to a separate disk path, the verification command, nightly backups of both databases and the files they refer to, and a scripted restore.

## Known traps
- Two seal workers must not break the chain.
- A checkpoint write must be complete or absent, never half written, and never go backwards.
- The two databases are dumped at slightly different moments. After a restore, the relay sweep must repair the gap without duplicates.
- A backup that was never restored does not count.

## Done when
- IT10 passes on another machine or a clean container. Changing, removing or reordering a sealed record on a test copy is reported.
- `docs/runbook.md` has start, stop, backup, restore and verify, each command tested.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Follow the runbook yourself on a second machine without help from an agent.
