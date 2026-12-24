-- The table of an applicant's skills from 17.0 or older is out of the way of the new one.
--
-- 18.0 moved the skills to the candidate and left the old table behind; the 19.0 script makes a
-- table of that name and stops when there is one. Only a table no field uses is renamed.
DO $oom$
BEGIN
  IF to_regclass('hr_applicant_hr_skill_rel') IS NULL THEN
    RETURN;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM ir_model_fields
                  WHERE relation_table = 'hr_applicant_hr_skill_rel') THEN
    ALTER TABLE hr_applicant_hr_skill_rel RENAME TO oom_old_hr_applicant_hr_skill_rel;
    ALTER INDEX IF EXISTS hr_applicant_hr_skill_rel_pkey
      RENAME TO oom_old_hr_applicant_hr_skill_rel_pkey;
    ALTER INDEX IF EXISTS hr_applicant_hr_skill_rel_hr_skill_id_hr_applicant_id_idx
      RENAME TO oom_old_hr_applicant_hr_skill_rel_idx;
  END IF;
END $oom$;
