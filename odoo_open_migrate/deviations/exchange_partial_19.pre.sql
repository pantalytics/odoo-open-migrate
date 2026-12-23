-- A paid invoice stays paid (docs/spikes/hop_18_19.md).
--
-- 18.0 can keep the exchange difference entry of a payment on the full
-- reconciliation, 19.0 only on a partial one. OpenUpgrade copies the last partial
-- reconciliation to hold it, amount included, so that amount counts twice and both
-- journal items are open again. Here the entry goes to the last partial that has
-- none, before OpenUpgrade runs, so there is nothing left to copy. Without a free
-- partial the entry and its reconciliation stay, and only this link goes; it is kept
-- in oom_exchange_move_id.
DO $oom$
DECLARE
  n bigint;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                  WHERE table_schema = 'public' AND table_name = 'account_full_reconcile'
                    AND column_name = 'exchange_move_id') THEN
    RETURN;
  END IF;
  ALTER TABLE account_full_reconcile ADD COLUMN IF NOT EXISTS oom_exchange_move_id int;

  UPDATE account_partial_reconcile p SET exchange_move_id = f.exchange_move_id
    FROM account_full_reconcile f
   WHERE f.exchange_move_id IS NOT NULL
     AND p.id = (SELECT max(x.id) FROM account_partial_reconcile x
                  WHERE x.full_reconcile_id = f.id AND x.exchange_move_id IS NULL)
     AND NOT EXISTS (SELECT 1 FROM account_partial_reconcile x
                      WHERE x.full_reconcile_id = f.id
                        AND x.exchange_move_id = f.exchange_move_id);
  UPDATE account_full_reconcile
     SET oom_exchange_move_id = exchange_move_id, exchange_move_id = NULL
   WHERE exchange_move_id IS NOT NULL;
  GET DIAGNOSTICS n = ROW_COUNT;
  RAISE NOTICE 'exchange_partial_19: % exchange entries kept on a partial reconciliation', n;
END $oom$;
