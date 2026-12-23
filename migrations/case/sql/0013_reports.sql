-- case_db: what reports need.

-- The frozen content of a snapshot. Every file of a report is made from this and nothing else.
CREATE TABLE reports.documents (
  case_id     uuid NOT NULL,
  snapshot_id uuid PRIMARY KEY,
  body        jsonb NOT NULL,
  FOREIGN KEY (case_id, snapshot_id) REFERENCES reports.snapshots (case_id, snapshot_id)
);
CREATE TRIGGER snapshot_member_guard BEFORE INSERT ON reports.documents
  FOR EACH ROW EXECUTE FUNCTION reports.snapshot_member_guard();
CREATE TRIGGER no_change BEFORE UPDATE OR DELETE ON reports.documents
  FOR EACH ROW EXECUTE FUNCTION audit.forbid_change();
ALTER TABLE reports.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE reports.documents FORCE ROW LEVEL SECURITY;
CREATE POLICY case_read ON reports.documents FOR SELECT USING (control.case_visible(case_id));
CREATE POLICY case_insert ON reports.documents FOR INSERT WITH CHECK (control.case_writable(case_id));

-- The file is kept with its digest, so a later change of either is noticed at download. The column
-- may be empty only because the baseline checks insert rows without a file; the service always writes it.
ALTER TABLE reports.exports ADD COLUMN content bytea;
ALTER TABLE reports.exports DROP CONSTRAINT exports_format_check;
ALTER TABLE reports.exports ADD CONSTRAINT exports_format_check
  CHECK (format IN ('pdf','csv','xlsx','json','evidence_zip'));

GRANT SELECT ON reports.documents TO ct_api, ct_service;
GRANT INSERT ON reports.documents, reports.exports TO ct_worker;
