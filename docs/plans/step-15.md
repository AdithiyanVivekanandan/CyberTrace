# Step 15 plan: uploads and approved sources

Branch `step-15-uploads-and-approved-sources`, from step 14. No contract change.

## Shape

- **Intake** (`make intake`): a second capture process with the capture logins, listening on `127.0.0.1:8004`,
  separate from the public webhook port. Every request needs `CYBERTRACE_INTAKE_SECRET`. Without the secret it
  refuses everything.
  - `POST /intake/documents?case_id=` takes the file bytes.
  - `POST /intake/sources` takes only a source ID. The address comes from case_db, never from the request.
- **Parsing** runs in a child process with limits on memory, CPU, time, pages and text. It gets no
  environment, so no secret. PDF text with `pypdf` (new dependency); page text with the standard library.
- **Fetching** is in intake. It resolves the name once, refuses unless every address is public, connects to
  the checked address (TLS still checks the name), follows at most five redirects and checks each again.

## Files

`capture/{intake,documents,fetch,parse}.py`, `core/intake_client.py`, `domains/sources/{schemas,repo,service,router}.py`,
`domains/intelligence/service.py` (web pages go to the collection agent), `worker/{steps,tools}.py`,
`api/{app,middleware}.py` (a larger body for the upload route only), `core/config.py`, `migrations/case` 0011.

## Migration (case 0011)

- `channel.intake_connection(case, 'upload'|'website')`: the tenant's connection for uploads or fetched pages,
  made on first use. A definer function, because capture reads no table.
- `control.approved_source(source)`: case and address, only while approved and not revoked.
- Routing: the job for a document starts from the event that holds its text, not from the raw upload.

## Transaction boundaries

1. Upload: the API checks in a case transaction that the user may write to the case, then calls intake with
   no transaction open.
2. Intake stores the original (receipt, event revision 1, artifact reference) and commits. Only then is it
   parsed. The text is a second evidence transaction: event revision 2, origin system.
3. A page: the original bytes are committed before they are parsed. The approval is checked before the fetch
   and again before storing.
4. Approving a source enqueues `source_fetch` in the same transaction.

## Failure cases and tests

| Case | Behaviour |
|---|---|
| Not a PDF, whatever its name says | 415, digest-only rejection, nothing stored |
| Over 20 MB | 413 |
| Encrypted, broken, over 500 pages, too much text, parser over its limits | 422 with the reason; the original stays as evidence |
| The same file again | the first record is returned |
| Viewer, stranger, unknown case | refused before the file is read |
| Intake without the secret | 401, nothing read |
| Private, loopback, link-local, metadata, mapped, NAT64 addresses; a mixed answer | `BLOCKED_ADDRESS` |
| Redirect to such an address; a name that changes its answer | checked again; connects only to what was checked |
| Source revoked while its job waits | nothing is fetched; a fetched page of a revoked source reaches no agent |
| File names and paths in the request | ignored: no file name is taken, nothing is written to disk |

## Choices

- Only `page` scope is accepted: nothing here crawls a site.
- Uploads are content-addressed, so they need no `Idempotency-Key`.
