# Step 07: Model gateway and Qwen benchmark

Risk: normal. Planned dates: 28 to 29 Dec. Branch: `step-07-model-gateway-and-qwen-benchmark`

**Read first:** 02 section 7 (model gateway); 01 section 9. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
One controlled door to the local model, with measured limits.

## Build
- A client for the local OpenAI-compatible endpoint (Ollama or vLLM, chosen by settings), a bounded queue, a limit on calls in flight, the four priorities, timeouts, cancellation, and structured output checked against the contract with one repair retry.
- A fake model for tests that can be slow, down, wrong, cut off or hostile on demand.
- A benchmark command that reports valid JSON rate, Tamil-English extraction accuracy on the fixtures, and response times at one and four calls at once. Save results to `docs/benchmarks/`.

## Known traps
- A cancelled or timed-out call must free its slot. Prove it.
- Low-priority work must still move eventually.
- If workers run as several processes, a limit kept in memory applies to each one. Either run the gateway as one shared process, as the design allows, or enforce the limit in one place.
- The external model path stays off unless the case allows it. Check before sending, not only when recording.

## Done when
- Tests cover queue full, timeout, model down, invalid output, repair success and repair failure.
- The benchmark has been run on the real machine, or PROGRESS.md says it has not.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Run the benchmark on the demo machine. If replies take too long, try a smaller Qwen model before writing more code.
