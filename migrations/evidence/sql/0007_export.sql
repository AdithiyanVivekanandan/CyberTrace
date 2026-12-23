-- evidence_db: the worker builds evidence packages. It gets original bytes only through the function
-- that refuses a receipt shared with another case, and every such read is recorded.
GRANT EXECUTE ON FUNCTION capture.receipt_for_case(uuid, uuid, text, text) TO ct_evidence_reader;
