-- Contracts as versions of the employee (docs/spikes/hop_18_19.md).
--
-- 19.0 has no state on a contract: the active version with the latest date counts.
-- OpenUpgrade makes every contract an active version, so a cancelled or a draft one
-- can become the employee's present contract, with its wage. It also writes today's
-- department and job on the contracts of the past.
--
-- In force is what 18.0 itself counts: not archived, not cancelled, and a draft only
-- when it is marked ready (kanban_state "done").
-- 1. A contract not in force is archived. An employee who has nothing else keeps the
--    latest one as a version without a contract; its old end date is in oom_date_end.
-- 2. A version that is not the present one gets its own department and job back.
DO $oom$
DECLARE
  archived bigint;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                  WHERE table_schema = 'public' AND table_name = 'hr_version'
                    AND column_name = 'oom_active') THEN
    RETURN;  -- no contracts in this database
  END IF;

  CREATE TEMP TABLE oom_version ON COMMIT DROP AS
  SELECT v.id, v.employee_id, v.date_version, e.active AS employed,
         v.oom_active IS NULL  -- made by OpenUpgrade, for an employee without a contract
         OR (v.oom_active AND v.state IS DISTINCT FROM 'cancel'
             AND (v.state IS DISTINCT FROM 'draft' OR v.kanban_state = 'done')) AS in_force
    FROM hr_version v JOIN hr_employee e ON e.id = v.employee_id;

  CREATE TEMP TABLE oom_kept ON COMMIT DROP AS  -- employees with nothing in force
  SELECT DISTINCT ON (employee_id) id, employee_id FROM oom_version o
   WHERE NOT EXISTS (SELECT 1 FROM oom_version i
                      WHERE i.employee_id = o.employee_id AND i.in_force)
   ORDER BY employee_id, date_version DESC, id DESC;

  UPDATE hr_version v SET active = false
    FROM oom_version o
   WHERE o.id = v.id AND NOT o.in_force AND v.active
     AND v.id NOT IN (SELECT id FROM oom_kept);
  GET DIAGNOSTICS archived = ROW_COUNT;
  UPDATE hr_version SET contract_date_start = NULL, contract_date_end = NULL
   WHERE id IN (SELECT id FROM oom_kept);

  -- The present version, as hr.employee computes it: the latest that has begun, else the first.
  WITH present AS (
    SELECT DISTINCT ON (employee_id) employee_id, id FROM oom_version
     WHERE in_force OR id IN (SELECT id FROM oom_kept)
     ORDER BY employee_id, date_version <= current_date DESC,
              CASE WHEN date_version <= current_date THEN date_version END DESC,
              date_version, id
  )
  UPDATE hr_employee e SET current_version_id = p.id FROM present p
   WHERE p.employee_id = e.id AND e.current_version_id IS DISTINCT FROM p.id;

  UPDATE hr_version v
     SET department_id = coalesce(d.id, v.department_id), job_id = coalesce(j.id, v.job_id)
    FROM hr_version o
    LEFT JOIN hr_department d ON d.id = o.oom_department_id
    LEFT JOIN hr_job j ON j.id = o.oom_job_id
   WHERE o.id = v.id AND v.oom_active IS NOT NULL
     AND NOT EXISTS (SELECT 1 FROM hr_employee e WHERE e.current_version_id = v.id);

  RAISE NOTICE 'hr_contract_19: % contracts not in force archived, % employees without a contract',
    archived, (SELECT count(*) FROM oom_kept);
END $oom$;
