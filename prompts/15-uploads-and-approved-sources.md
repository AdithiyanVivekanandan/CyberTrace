# Step 15: Uploads and approved sources

Risk: critical. Planned dates: 8 to 9 Jan. Branch: `step-15-uploads-and-approved-sources`

**Read first:** 02 sections 5, 7, 8; 01 section 6. (01 = `docs/design/01-database-design.md`, 02 = `docs/design/02-fastapi-design.md`.)

## Goal
Files and web pages become evidence with a digest before anything parses them.

## Build
- Upload: the API checks case access and streams the file to capture, which stores the original and its digest, then a document extraction job runs.
- Approved sources: request, approve, revoke, then a fetch job that stores the page as evidence before Member 3's agent sees it.
- PDF text extraction in a separate process with limits on time, memory, pages and output.

## Known traps
- Check the real file type, not its name or header. Never use a user's file name as a path. Encrypted, broken and enormous PDFs get a clear refusal.
- The fetcher must not reach internal addresses. Resolve once, refuse private, loopback, link-local and metadata ranges for IPv4 and IPv6, connect to the checked address, and check again on every redirect.
- The internal call from API to capture needs its own secret and must not be reachable from outside.
- Fetching happens in a component that has network access and is not an agent.

## Done when
- Tests cover a renamed file, a compressed bomb, path tricks, redirects to an internal address, a DNS answer that changes, and a source revoked while its job waits.
- An uploaded PDF produces findings with page and span references.
- `make check` passes, and `docs/PROGRESS.md` states what is tested and what is not.

## The owner checks by hand
Upload a normal PDF, a renamed image and a 200 MB file.
