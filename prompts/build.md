# How to build a step

The owner names a step file. Work on that step only.

1. Read `docs/PROGRESS.md`, the step file and the design sections it names. Confirm the previous step is merged and `make check` is green, then create the step's branch.
2. Plan first. List the files, the transaction boundaries, what happens on failure at each point, and one test for every "Done when" item and every "Known trap". List anything in the design that is unclear or contradictory. Wait for the owner to approve the plan.
3. Build in small commits. For each behaviour, write the test, see it fail for the right reason, then write the code.
4. Run `make check`. Fix causes, not symptoms.
5. Read your own diff once as a stranger. Remove anything the step did not ask for.
6. Update `docs/PROGRESS.md`, and `docs/DECISIONS.md` if you made a choice.
7. Finish with: what works, the exact commands and last lines of output, what is not tested, and the hand checks for the owner.
