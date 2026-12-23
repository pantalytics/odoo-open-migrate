-- The destination of a stock move that is done, or that belongs to a repair.
--
-- 18.0 splits the destination of a move in two: where it goes now, and where it ends.
-- OpenUpgrade gives every move the destination of its transfer, or of its operation
-- type. For a move that is done that rewrites history: a scrap from a receipt says it
-- went to stock, a part taken out in a repair says it was used up. The quants stay
-- right, but the stock of a past date and the moves report are wrong. A repair that is
-- still open would then put its parts in the wrong place.
-- What 17.0 had is kept by OpenUpgrade in a legacy column, so it is put back from there.
-- A move still to do keeps what OpenUpgrade gave it, the split 18.0 needs.
DO $oom$
DECLARE
  old text := 'openupgrade_legacy_18_0_location_dest_id';
  repair text := '';
  moved bigint;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                  WHERE table_schema = 'public' AND table_name = 'stock_move'
                    AND column_name = old) THEN
    RETURN;  -- no stock in this database
  END IF;
  IF EXISTS (SELECT 1 FROM information_schema.columns
              WHERE table_schema = 'public' AND table_name = 'stock_move'
                AND column_name = 'repair_line_type') THEN
    repair := ' OR m.repair_line_type IS NOT NULL';
  END IF;

  EXECUTE format(
    'UPDATE stock_move m SET location_dest_id = m.%1$I
      WHERE m.%1$I IS NOT NULL AND m.location_dest_id <> m.%1$I
        AND (m.state = ''done''%2$s)', old, repair);
  GET DIAGNOSTICS moved = ROW_COUNT;
  IF moved > 0 THEN
    RAISE NOTICE 'stock_dest_18: % moves have their own destination back', moved;
  END IF;
END $oom$;
