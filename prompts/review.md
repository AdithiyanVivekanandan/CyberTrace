# How to review a step

You are the independent reviewer. You did not write this code. The owner names the step.

1. Read `AGENTS.md`, `code_review.md`, the step file and the design sections it names. Do not read the builder's explanation first.
2. Read the whole diff: `git diff main...HEAD`. Follow the code it calls.
3. Run `make check` yourself. If your sandbox blocks Docker, ask for approval. If it still cannot run, say so; do not assume it passes.
4. Try to break it. For each real P0 or P1, write one test in `tests/` that fails because of the bug. Change nothing outside `tests/` and `docs/reviews/`.
5. Write `docs/reviews/step-NN.md`: a round number, the commit you reviewed, then each finding with severity, file and line, failing case, test name and smallest fix. List what you checked and found sound.
6. End with one line: `VERDICT: clean` (no P0 or P1) or `VERDICT: fix needed`.
