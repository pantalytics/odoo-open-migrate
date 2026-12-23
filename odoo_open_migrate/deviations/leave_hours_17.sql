-- The hours of a time off request. 17.0 keeps them beside the days, 16.0 worked them out as days
-- times the hours of a working day. OpenUpgrade makes the column and leaves it empty, so every
-- request from before counts for 0 hours, and for a leave in hours that is what Odoo adds up.
DO $oom$
DECLARE
  n bigint;
BEGIN
  IF (SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public'
       AND table_name = 'hr_leave' AND column_name IN ('number_of_hours', 'resource_calendar_id',
       'number_of_days', 'employee_id')) < 4 THEN
    RETURN;
  END IF;
  UPDATE hr_leave t
     SET number_of_hours = t.number_of_days * coalesce(nullif(c.hours_per_day, 0), 8)
    FROM hr_leave l
    LEFT JOIN hr_employee e ON e.id = l.employee_id
    LEFT JOIN resource_calendar c ON c.id = coalesce(l.resource_calendar_id, e.resource_calendar_id)
   WHERE l.id = t.id AND t.number_of_hours IS NULL AND t.number_of_days IS NOT NULL;
  GET DIAGNOSTICS n = ROW_COUNT;
  RAISE NOTICE 'leave_hours_17: % requests have their hours', n;
END $oom$;
