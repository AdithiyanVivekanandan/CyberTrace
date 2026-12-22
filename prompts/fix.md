# How to fix review findings

1. Read `docs/reviews/step-NN.md` for the step the owner names.
2. Take one finding at a time, P0 first. Run its failing test. If you cannot reproduce it, write down the evidence and leave the code alone.
3. Fix the cause with the smallest change. Look for the same mistake elsewhere in the repo.
4. Never change the reviewer's test to make it pass. If the test itself is wrong, explain and wait for the owner.
5. Run `make check`. Under each finding write: fixed in which commit, or rejected with the evidence. Commit the tests with the fixes.
