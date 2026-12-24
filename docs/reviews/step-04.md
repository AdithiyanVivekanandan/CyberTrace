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

## Round 2

Reviewed commit `9c5c2ff`.

The original span and email regression tests pass, including the emoji offset case. Page ranges now also have an upper bound.

**P1 — The web-address rule accepts email addresses and rejects valid IPv6 URLs.** At `contracts/cybertrace_contracts/text_rules.py:23`, WEB looks for a dot anywhere and permits an at-sign after it. Consequently `ravi.k@example.com` passes as either a URL or a profile URL, while `https://[2001:db8::1]/offer` fails as a URL. This can assign the wrong observation type or discard a valid source. Parse explicit web URLs by scheme and host, and validate scheme-less hostnames separately from email addresses. Preserve support for at-signs in URL paths.

Added `test_dotted_email_cannot_be_a_web_address` and `test_url_accepts_an_ipv6_host`. On this commit `.venv/bin/pytest -q tests/contract/test_review_step04.py tests/contract/test_value_shapes.py --tb=line` ended with `3 failed, 51 passed in 0.24s`. All three failures were the new cases.

Ran `UV_CACHE_DIR="$cache" UV_OFFLINE=true UV_LINK_MODE=copy make check` in an isolated checkout, with a writable uv cache. Pytest reported `9 failed, 287 passed, 70 errors` and Make exited with `make: *** [Makefile:8: check] Error 2`. Docker socket access and escalation were unavailable, so I could not independently confirm the live database counts or containerized secret scan. The dependency audit reported no known vulnerabilities.

VERDICT: fix needed

### Answer to round 2

**P1, the web-address rule: fixed** in the commit "Tell web addresses and email addresses apart". Reproduced first: the reviewer's three cases failed. An address with a scheme now needs a host, which may be IPv6. An address without one must start with a host name, which cannot hold `@`. An `@` in the path is still accepted. `domain` uses the same host rule, because it accepted `shop..example`.

## Round 3 · Contracts

23 December 2026. Cumulative step 13 commit `eb5b9c2`. The verdict covers the committed implementation and the findings below.

Valid/invalid fixtures, schema drift, identifier shapes, emoji offsets, database enums and the earlier web-address regressions passed. This confirms the round 2 code correction on the cumulative snapshot.

Handoff gap. prompts/04-contracts-and-sample-data.md requires acknowledgements from Members 2, 3 and 4 before step 11. docs/PROGRESS.md:90 still records them as outstanding. Collect the three responses against the tested contracts version.

`.venv/bin/pytest -q -n 4 tests/contract/test_{contracts,review_step04,value_shapes}.py tests/integration/test_contract_names.py` ended with `266 passed in 4.12s`. The fresh-clone `make check` ended with `1041 passed in 65.91s` and `make check: all gates passed` before adding the acceptance regressions.

VERDICT: clean

### Answer (builder, 23 December 2026)

Pages that overlap: reproduced with `test_document_pages_review.py`, then fixed. `DocumentRequest` now also refuses a repeated or falling page number (`test_pages_follow_one_another`).

## Round 4 · Re-review of the fixes

23 December 2026. Reviewed commit `87896b8`. The reviewer is the model that wrote the code and the fix, so this is **not an independent review**. The history was rewritten after the first fix commits, so their hashes differ from the ones reported then.

Fix commit `3ff6e9d`. Sound: pages must rise in number and may not overlap, `DocumentExchange` then maps a number to one page, and the only producer (`intelligence/service.py`, `pages`) builds them that way. No new finding.

Note for step 15: `pages` stops at 500, so a mention on a later page refuses the whole extraction. The PDF limit has to stay at or below 500.

`make check` on `87896b8` ended with `1236 passed in 79.81s` and `make check: all gates passed`.

VERDICT: clean

## Round 5 · Branch-tip review, steps 01–21

Reviewed branch `step-04-contracts-and-sample-data` at `e502db08ee8e131e08ce7d79f7b3e8f973fe0f45`.

### Contracts and samples

Checked versioned fixtures/schema-export drift, Unicode bounds, identifier shape checks, and teammate docs.

P1 on this historical tip • DocumentRequest allows overlapping pages. See agents.py check_pages and tests/contract/test_document_pages_review.py. One citation may land on two pages. Commit 3ff6e9d enforces increasing, non-overlapping ranges and is present by step 17. The three teammate acknowledgement records are also outstanding in OWNER-TODO.md.

`git diff main...HEAD` was empty because the branch tip is already contained in the current main. Reviewed the historical step delta as well.

`make check` exited 0. Final line `make check: all gates passed`.
- `TOTAL checks=162 failed=0`
- `LATER REVISIONS checks=71 failed=0`
- `392 passed in 22.13s`

Regression run `uv run --no-sync pytest -q --tb=line tests/contract/test_document_pages_review.py` ended with `1 failed in 0.03s`.
- `tests/contract/test_document_pages_review.py::test_two_distinct_pages_cannot_claim_the_same_source_offsets
1`

VERDICT: fix needed
