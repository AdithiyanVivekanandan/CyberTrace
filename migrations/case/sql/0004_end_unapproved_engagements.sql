-- case_db: an engagement that was never approved can still be terminated or expire (01 section 11,
-- figure 8). The baseline rule refused both, so consent could not be withdrawn while an engagement
-- was PENDING, and one expired PENDING engagement stopped control.expire_engagements() for all.
ALTER TABLE control.engagements
  DROP CONSTRAINT engagements_check,
  ADD CONSTRAINT engagements_approved_ck
    CHECK (mode IN ('PENDING', 'TERMINATED', 'EXPIRED') OR approved_by IS NOT NULL);
