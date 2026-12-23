# Step 19: profiles, reports and exports

Files: `domains/reports/` (document, repo, service, render, router), migrations case 0013 and
evidence 0007, `EvidenceReader.originals`, worker jobs `profile` and `report`.

Design
- Snapshot job: one statement reads the whole case; texts come from the evidence reader; the
  profiling agent sees one account of that content; one commit stores snapshot, inputs, items,
  document, assessments and profiles. The snapshot ID is the job ID.
- Report job: renders only from the stored document; one commit stores the report and its five
  files with their digests. The report ID is the job ID.

Failure cases: an unread message makes a partial preview that cannot be released; a changed file
fails its digest check at download and release; a receipt shared with another case is left out;
formula text is quoted in CSV and XLSX; markup in messages is escaped in the PDF.

Tests: `worker/test_reports.py`, `api/test_reports_api.py`, access matrix rows.
