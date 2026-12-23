-- Which purchase orders are locked: state "done" in 18.0, which OpenUpgrade turns
-- into "purchase" without a trace. Read by purchase_lock_19.sql.
DO $oom$
BEGIN
  IF to_regclass('purchase_order') IS NOT NULL THEN
    ALTER TABLE purchase_order ADD COLUMN IF NOT EXISTS oom_locked boolean;
    UPDATE purchase_order SET oom_locked = (state = 'done');
  END IF;
END $oom$;
