# Step 20: sealing, backup and restore

Files: `cybertrace/seal/`, `scripts/backup.sh`, `scripts/restore.sh`, `docs/runbook.md`.

Transactions: one per batch, under the manifest's advisory lock, so two sealers cannot fork the
chain. The checkpoint is written after the commit, atomically, forward only, and only if the previous
one is still in the chain.

Failure cases: changed, removed, truncated and reordered records; a restored older database; the gap
between the two dumps (case_db is dumped first, the relay sweep repairs it); a queued message sent
twice after a restore (queued sends are canceled).

Tests: `tests/integration/test_seal.py`.
