-- A time off request keeps the days and hours it was asked, and approved, for. The update to
-- 18.0 works them out again for a request in hours that waits for approval, before its new
-- fields for the hours are filled: three days became one.
DO $oom$
DECLARE
  n bigint;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                  AND table_name = 'hr_leave' AND column_name = 'oom_days') THEN
    RETURN;
  END IF;
  UPDATE hr_leave SET number_of_days = oom_days, number_of_hours = coalesce(oom_hours, number_of_hours)
   WHERE oom_days IS NOT NULL
     AND (number_of_days IS DISTINCT FROM oom_days
          OR (oom_hours IS NOT NULL AND number_of_hours IS DISTINCT FROM oom_hours));
  GET DIAGNOSTICS n = ROW_COUNT;
  ALTER TABLE hr_leave DROP COLUMN oom_days, DROP COLUMN oom_hours;
  RAISE NOTICE 'leave_days_18: % requests keep their days', n;
END $oom$;
