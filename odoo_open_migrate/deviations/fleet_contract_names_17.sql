-- A vehicle contract keeps the name a person gave it. Odoo works that name out again from the
-- vehicle and the kind of contract as soon as either is written, and an update writes the
-- kinds the app came with.
DO $oom$
DECLARE
  n bigint;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                  WHERE table_schema = 'public' AND table_name = 'fleet_vehicle_log_contract'
                    AND column_name = 'oom_name') THEN
    RETURN;
  END IF;
  UPDATE fleet_vehicle_log_contract SET name = oom_name
   WHERE oom_name <> '' AND name IS DISTINCT FROM oom_name;
  GET DIAGNOSTICS n = ROW_COUNT;
  ALTER TABLE fleet_vehicle_log_contract DROP COLUMN oom_name;
  RAISE NOTICE 'fleet_contract_names: % names kept', n;
END $oom$;
