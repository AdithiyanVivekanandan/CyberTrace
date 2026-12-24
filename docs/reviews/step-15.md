# Step 15 review

## Round 1 · Branch-tip review, steps 01–21

Reviewed branch `step-15-uploads-and-approved-sources` at `cb851e9a414950c5817f2790711389a5372cf445`.

### Uploads and approved sources

Checked file type and parser/media limits, page and span provenance, bounded original capture, DNS/redirect denial fixtures, source revocation and real-runtime reads.

P1 • Original upload association survives neither interruption nor retry. At capture/documents.py:61–68, the original receipt is committed, yet case association and outbox work occur after parsing. When the parser is interrupted, retry writes a second receipt and the first has no case event. Confirmed with a synthetic PDF by tests/integration/intake/test_review_step15.py, 2 receipts instead of 1. Persist a case-bound pending upload plus receipt ID before parsing and resume it by the stable case/file key. Real HTTPS and the owner’s large-file hand check remain unverified.

Reviewed the `git diff main...HEAD` scope and the step delta.

`make check` exited 0. Final line `make check: all gates passed`.
- `TOTAL checks=162 failed=0`
- `LATER REVISIONS checks=109 failed=0`
- `1502 passed in 92.66s (0:01:32)`

Regression run `uv run --no-sync pytest -q --tb=line tests/integration/intake/test_review_step15.py` ended with `1 failed in 2.17s`.
- `tests/integration/intake/test_review_step15.py::test_a_retry_uses_the_original_receipt_after_parser_interruption
1`

**Follow-up on the edited working tree.** The new receipt-reuse query keys on provider, connection and digest (capture/repo.py:161), while the intake connection is tenant-wide and the pending receipt has no case or attempt key. That is weaker than persisting a case-bound receipt before parsing. The read and insert are also separate statements without serialization for an overlapping first upload. The one-interruption regression checks the simple retry only.

The later tracked working-tree patch passed this initial regression in a disposable checkout. The follow-up run ended with 5 passed, 2 failed in 8.39s. The two remaining failures were CI workflow presence and profile-run membership. These working-tree changes were uncommitted at snapshot time.

VERDICT: fix needed
