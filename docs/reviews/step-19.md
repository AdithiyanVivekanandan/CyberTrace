# Step 19 review

## Round 1 · Branch-tip review, steps 01–21

Reviewed branch `step-19-profiles-reports-and-exports` at `6cc6f745f37522686c727552c14634391b406116`.

### Profiles, reports and exports

Checked frozen re-render, citation IDs, spreadsheet quoting, file digests and evidence ZIP manifest checks.

P1 • An unrelayed event is silently omitted from completeness. reports/document.py:36 builds inputs from work.inbox only. A committed event in evidence_db with a pending outbox produced coverage_complete=true (tests/integration/worker/test_review_step19.py). Freeze the authoritative evidence input IDs and keep any unrelayed ID pending until it can be included or explicitly excluded. Remaining gap: sample tests verify that citation IDs exist; they do not verify a clickable source for every statement or real teammate profile output. PROGRESS.md:413 also overstates byte-stability coverage for all five formats: the re-render assertion compares JSON, PDF, CSV and XLSX; the ZIP has a separate manifest consistency test.

`make check` is still pending for this branch.

Regression run `uv run --no-sync pytest -q --tb=line tests/integration/worker/test_review_step19.py` ended with `1 failed in 2.44s`.
- `tests/integration/worker/test_review_step19.py::test_snapshot_with_unrelayed_evidence_is_not_complete
1`

**P1 • The audit trail omits the profiling run from the frozen snapshot.** In reports/repo.py:93–99 the snapshot membership inserts only observation and link-version IDs, although the worker generates and stores an account profile linked to an agent run. The real report fixture produced a profile run and zero agent-run membership rows. Tests/integration/worker/test_review_step19.py::test_snapshot_pins_the_profile_run_it_used failed on the captured step 21 source. Pin the exact profile and run IDs at snapshot creation along with their supporting items. This is a separate defect from unrelayed evidence coverage.

The uncommitted demo variation available at review start successfully released a final report with five matching digests on the simulated scenario. That result does not validate every snapshot input or source link.

The later tracked working-tree patch passed this initial regression in a disposable checkout. The follow-up run ended with 5 passed, 2 failed in 8.39s. The two remaining failures were CI workflow presence and profile-run membership. These working-tree changes were uncommitted at snapshot time.

**P1 • PDF citations are printed identifiers with no link target.** reports/render.py:187 emits the evidence event IDs in the observations table. All three pages of the available sample rendered readably and had zero PDF link annotations. The fresh report fixture confirmed the omission with the targeted test `test_pdf_evidence_citations_open_their_source` (`1 failed, 2 deselected in 2.55s`). Render navigable links to authorized evidence views or to specific evidence entries within the export, then follow each citation in the acceptance test. The inspected sample contained no Tamil. It provides no coverage of Tamil rendering.

VERDICT: verification pending
