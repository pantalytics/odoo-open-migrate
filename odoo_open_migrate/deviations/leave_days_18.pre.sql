-- The days and hours of each time off request as they are (leave_days_18.sql).
DO $oom$
BEGIN
  IF (SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public'
       AND table_name = 'hr_leave' AND column_name IN ('number_of_hours', 'number_of_days')) = 2
  THEN
    ALTER TABLE hr_leave ADD COLUMN IF NOT EXISTS oom_days double precision;
    ALTER TABLE hr_leave ADD COLUMN IF NOT EXISTS oom_hours double precision;
    UPDATE hr_leave SET oom_days = number_of_days, oom_hours = number_of_hours;
  END IF;
END $oom$;
