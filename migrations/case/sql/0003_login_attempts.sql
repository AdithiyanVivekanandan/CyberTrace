-- case_db: limits on login attempts, shared by every API process.

-- Holds a digest of the email that was typed, so it never says which emails exist.
CREATE TABLE control.login_attempts (
  attempt_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  email_sha256 bytea NOT NULL CHECK (octet_length(email_sha256) = 32),
  address      text NOT NULL CHECK (char_length(address) BETWEEN 1 AND 100),
  at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX login_attempts_email_ix ON control.login_attempts (email_sha256, at);
CREATE INDEX login_attempts_address_ix ON control.login_attempts (address, at);
CREATE INDEX login_attempts_at_ix ON control.login_attempts (at);
ALTER TABLE control.login_attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE control.login_attempts FORCE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, DELETE ON control.login_attempts TO ct_definer;

-- Counts an attempt before the password is checked, so parallel guesses cannot pass the limit.
-- A refused attempt is not counted: the limit always ends 15 minutes after the attempts that hit it.
CREATE FUNCTION control.begin_login_attempt(p_email_sha256 bytea, p_address text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = control, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('control.login_attempts'));
  DELETE FROM control.login_attempts WHERE at <= now() - interval '15 minutes';
  IF (SELECT count(*) FROM control.login_attempts WHERE email_sha256 = p_email_sha256) >= 10
     OR (SELECT count(*) FROM control.login_attempts WHERE address = p_address) >= 50 THEN
    RETURN false;
  END IF;
  INSERT INTO control.login_attempts (email_sha256, address) VALUES (p_email_sha256, p_address);
  RETURN true;
END $$;

-- Called after a correct password.
CREATE FUNCTION control.clear_login_attempts(p_email_sha256 bytea) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = control, pg_temp AS $$
  DELETE FROM control.login_attempts WHERE email_sha256 = p_email_sha256;
$$;

ALTER FUNCTION control.begin_login_attempt(bytea, text) OWNER TO ct_definer;
ALTER FUNCTION control.clear_login_attempts(bytea) OWNER TO ct_definer;
REVOKE ALL ON FUNCTION control.begin_login_attempt(bytea, text), control.clear_login_attempts(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control.begin_login_attempt(bytea, text), control.clear_login_attempts(bytea) TO ct_api;
