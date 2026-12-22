-- A purchase order is locked in 19.0 when it was in 18.0 (docs/spikes/hop_18_19.md).
--
-- OpenUpgrade locks by the company's setting instead: an order locked by hand opens
-- up, and in a company that locks confirmed orders a draft can no longer be edited.
DO $oom$
DECLARE
  n bigint;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                  WHERE table_schema = 'public' AND table_name = 'purchase_order'
                    AND column_name = 'oom_locked') THEN
    RETURN;
  END IF;
  UPDATE purchase_order SET locked = coalesce(oom_locked, false)
   WHERE locked IS DISTINCT FROM coalesce(oom_locked, false);
  GET DIAGNOSTICS n = ROW_COUNT;
  ALTER TABLE purchase_order DROP COLUMN oom_locked;
  RAISE NOTICE 'purchase_lock_19: % purchase orders set as they were', n;
END $oom$;
