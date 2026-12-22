-- testkit: assertions that check the exact SQLSTATE and constraint (or message fragment), not "any error".
CREATE SCHEMA IF NOT EXISTS testkit;
GRANT USAGE ON SCHEMA testkit TO PUBLIC;

CREATE OR REPLACE FUNCTION testkit.expect_error(q text, label text, want_state text, want text DEFAULT NULL)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE st text; msg text; cn text;
BEGIN
  BEGIN
    EXECUTE q;
  EXCEPTION WHEN OTHERS THEN
    GET STACKED DIAGNOSTICS st = RETURNED_SQLSTATE, msg = MESSAGE_TEXT, cn = CONSTRAINT_NAME;
    IF st = want_state AND (want IS NULL OR coalesce(cn, '') = want OR position(want IN msg) > 0) THEN
      RAISE NOTICE 'PASS | % | % %', label, st, coalesce(nullif(cn, ''), left(msg, 60));
      RETURN;
    END IF;
    RAISE EXCEPTION 'FAIL | % | wanted % "%" got % "%" (%)', label, want_state, coalesce(want, ''), st, coalesce(cn, ''), msg;
  END;
  RAISE EXCEPTION 'FAIL | % | wanted % but the statement succeeded', label, want_state;
END $$;

CREATE OR REPLACE FUNCTION testkit.ok(label text, cond boolean) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  IF cond IS TRUE THEN RAISE NOTICE 'PASS | %', label;
  ELSE RAISE EXCEPTION 'FAIL | % | condition was %', label, coalesce(cond::text, 'NULL'); END IF;
END $$;

-- sets the per-transaction identity the API/services would set
CREATE OR REPLACE FUNCTION testkit.ctx(u text, c text) RETURNS void LANGUAGE sql AS $$
  SELECT set_config('app.user_id', coalesce(u, ''), true), set_config('app.case_id', coalesce(c, ''), true);
$$;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA testkit TO PUBLIC;
