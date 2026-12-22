# Step 04 review

Round 1 · Reviewed commit `a5e6634`

1. **P1 — Out-of-range evidence spans pass validation.** At `contracts/cybertrace_contracts/base.py:57`, Python silently truncates a slice past the end of the source. The excerpt `ok` is accepted at offsets 1–4 in `😀ok`, a three-code-point string. Reject an end offset greater than the source length before comparing the excerpt. Regression test: `test_excerpt_cannot_extend_past_last_code_point`.
2. **P1 — Extraction skips type-specific format checks.** At `contracts/cybertrace_contracts/agents.py:117`, an exact span match is sufficient even for a typed identifier. Relabelling the valid fixture’s phone number as an email passes the full exchange validator. Validate the raw value against the declared identifier type as required by database design section 15. Regression test: `test_extraction_rejects_phone_digits_labelled_as_email`.

Both failures reproduced with `.venv/bin/pytest -q tests/contract/test_review_step04.py --tb=line`, ending with `2 failed in 0.03s`. Inspected the versioned models, fixtures, citation checks and schema export gate. Ran `UV_CACHE_DIR="$d/cache" UV_OFFLINE=true UV_LINK_MODE=copy make check` in an isolated checkout of this branch, with `d` set to the temporary review directory. Pytest reported `9 failed, 232 passed, 69 errors`. Make exited with `make: *** [Makefile:8: check] Error 2`. Docker socket access was denied and workspace escalation is disabled. Live PostgreSQL assertions, the baseline gates and the containerized secret scan remain independently unverified. The dependency audit also failed to complete.

VERDICT: fix needed

### Answer to round 1

Both reproduced first, and fixed in the commit "Refuse spans beyond the text and values of the wrong type".

1. **Fixed.** `check_span` refuses an end beyond the text. The same mistake was possible for the pages of a document request, so those are checked too.
2. **Fixed.** Each mention must have the loosest shape of its type. Extraction, collection and document analysis share the rule. Values of the right kind that cannot be normalized still pass, because step 11 keeps them for review.
