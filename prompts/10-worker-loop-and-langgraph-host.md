# Step 10: Worker loop and LangGraph host

Risk: critical. Planned dates: 31 Dec to 1 Jan. Branch: `step-10-worker-loop-and-langgraph-host`

**Read first:** 01 sections 9, 11; 02 sections 6, 7; the job functions in db/baseline/002_case_db.sql. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
Jobs survive crashes, slow models and lost leases with one correct result each.

## Build
- The worker: claim, heartbeat, run, validate, commit with `complete_job`, retry with backoff, dead letter, clean shutdown.
- The LangGraph host with the PostgreSQL checkpointer in schema `workflow`, its own small autocommit pool, and the job ID as thread ID. Create its tables once from the migrate job.
- `agent_runs` for every call, including failures, and the event routing for all job types.

## Known traps
- Follow the worker order in AGENTS.md exactly. No transaction may be open during a model call.
- If a heartbeat fails, cancel the running agent call and commit nothing.
- After a resume from a checkpoint, invocation numbers must not collide and must not hide a second call.
- Checkpoints must contain no message text. Write a test that searches the checkpoint tables for a marker string.
- `complete_job` with RETRY on the last attempt still waits before it becomes DEAD_LETTER. Show the user the real state.

## Done when
- IT9 passes by killing the process at each stage. A worker that wakes after losing its lease writes nothing.
- Fifty jobs across four workers finish once each.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Kill a worker while it runs a job, start another, and check there is one set of results and two recorded attempts.
