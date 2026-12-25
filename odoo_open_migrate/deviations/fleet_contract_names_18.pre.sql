-- The names of vehicle contracts as they are; fleet_contract_names puts them back after the hop.
DO $oom$
BEGIN
  IF to_regclass('fleet_vehicle_log_contract') IS NOT NULL THEN
    ALTER TABLE fleet_vehicle_log_contract ADD COLUMN IF NOT EXISTS oom_name varchar;
    UPDATE fleet_vehicle_log_contract SET oom_name = name;
  END IF;
END $oom$;
