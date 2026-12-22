-- What OpenUpgrade overwrites on a contract with the employee's present values.
-- Read by hr_contract_19.sql. The table goes on as hr_version, these columns with it.
DO $oom$
BEGIN
  IF to_regclass('hr_contract') IS NOT NULL THEN
    ALTER TABLE hr_contract ADD COLUMN IF NOT EXISTS oom_department_id int,
                            ADD COLUMN IF NOT EXISTS oom_job_id int,
                            ADD COLUMN IF NOT EXISTS oom_active boolean,
                            ADD COLUMN IF NOT EXISTS oom_date_end date;
    UPDATE hr_contract SET oom_department_id = department_id, oom_job_id = job_id,
                           oom_active = coalesce(active, false), oom_date_end = date_end;
  END IF;
END $oom$;
