-- case_db: claim_job dead-letters a job without telling anyone. The live feed must show the real state.

CREATE FUNCTION work.announce_dead_letter() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = work, pg_temp AS $$
BEGIN
  PERFORM audit.emit(NEW.case_id, 'job.updated',
                     jsonb_build_object('job_id', NEW.job_id, 'status', 'DEAD_LETTER'));
  RETURN NULL;
END $$;
ALTER FUNCTION work.announce_dead_letter() OWNER TO ct_definer;
REVOKE ALL ON FUNCTION work.announce_dead_letter() FROM PUBLIC;
CREATE TRIGGER announce_dead_letter AFTER UPDATE OF status ON work.jobs
  FOR EACH ROW WHEN (NEW.status = 'DEAD_LETTER') EXECUTE FUNCTION work.announce_dead_letter();
