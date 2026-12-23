# Step 18: correlation (written after the step)

Files: `domains/intelligence/correlate.py`, `correlate_repo.py`, the worker step, the review hook.
Transactions: read eligible accounts and observations; call the agent with none open; one commit
writes links, versions and support. Failures: a failed agent run leaves the rule-based links.
Tests: `tests/integration/worker/test_correlation.py`.
