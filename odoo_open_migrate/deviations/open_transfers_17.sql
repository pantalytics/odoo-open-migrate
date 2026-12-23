-- Transfers that are still open: how much they hold.
--
-- 16.0 has two figures on a line, reserved and done; 17.0 has one quantity and a mark
-- "picked". OpenUpgrade adds the two, and takes the reserved one in the product's unit
-- instead of the line's. Two dozen reserved becomes 24 dozen, and 5 reserved of which
-- 5 are done becomes 10; confirming the transfer then moves that much stock.
--
-- Here a line has what was done when anything was done, and is picked; else what was
-- reserved, and is not picked. As in 16.0, confirming moves what was done and leaves the
-- rest for a backorder. The reservation on the stock follows. Where it cannot, because
-- there is no stock record to reserve on, the transfer is named in a warning.
DO $oom$
DECLARE
  ids text;
BEGIN
  IF (SELECT count(*) FROM information_schema.columns
       WHERE table_schema = 'public' AND table_name = 'stock_move_line'
         AND column_name IN ('qty_done', 'reserved_qty', 'reserved_uom_qty', 'quantity',
                             'quantity_product_uom', 'picked')) < 6 THEN
    RETURN;
  END IF;

  CREATE TEMP TABLE oom_line ON COMMIT DROP AS
  SELECT l.id, l.move_id, l.picking_id, l.product_id, l.location_id, l.lot_id, l.package_id,
         l.owner_id, l.product_uom_id, d.done > 0 AS picked,
         CASE WHEN d.done > 0 THEN d.done ELSE coalesce(l.reserved_uom_qty, 0)::numeric END AS quantity,
         CASE WHEN d.done <= 0 THEN coalesce(l.reserved_qty, 0)::numeric
              WHEN lu.id = pu.id OR lu.category_id <> pu.category_id THEN d.done
              ELSE round(d.done / lu.factor * pu.factor / pu.rounding) * pu.rounding
         END AS quantity_product_uom,
         coalesce(l.reserved_qty, 0)::numeric AS reserved,
         t.type = 'product' AND s.usage NOT IN ('supplier', 'customer', 'inventory', 'production')
           AND NOT (s.usage = 'transit' AND s.company_id IS NULL) AS on_stock
    FROM stock_move_line l
    CROSS JOIN LATERAL (SELECT coalesce(l.qty_done, 0)::numeric AS done) d
    JOIN product_product p ON p.id = l.product_id
    JOIN product_template t ON t.id = p.product_tmpl_id
    JOIN uom_uom lu ON lu.id = l.product_uom_id
    JOIN uom_uom pu ON pu.id = t.uom_id
    JOIN stock_location s ON s.id = l.location_id
   WHERE coalesce(l.state, 'draft') NOT IN ('done', 'cancel');

  UPDATE stock_move_line l
     SET quantity = o.quantity, quantity_product_uom = o.quantity_product_uom, picked = o.picked
    FROM oom_line o WHERE o.id = l.id;

  UPDATE stock_move m
     SET quantity = q.quantity, picked = q.picked
    FROM (SELECT o.move_id, bool_or(o.picked) AS picked,
                 sum(CASE WHEN lu.id = mu.id OR lu.category_id <> mu.category_id THEN o.quantity
                          ELSE o.quantity / lu.factor * mu.factor END) AS quantity
            FROM oom_line o
            JOIN stock_move sm ON sm.id = o.move_id
            JOIN uom_uom lu ON lu.id = o.product_uom_id
            JOIN uom_uom mu ON mu.id = sm.product_uom
           GROUP BY o.move_id) q
   WHERE q.move_id = m.id AND m.state NOT IN ('done', 'cancel');

  -- What the line holds now against what 16.0 had reserved for it, per stock record.
  CREATE TEMP TABLE oom_reserve ON COMMIT DROP AS
  SELECT o.product_id, o.location_id, o.lot_id, o.package_id, o.owner_id,
         sum(o.quantity_product_uom - o.reserved) AS delta,
         array_agg(DISTINCT coalesce(o.picking_id, 0)) AS pickings, NULL::int AS quant_id
    FROM oom_line o WHERE o.on_stock
   GROUP BY 1, 2, 3, 4, 5
  HAVING sum(o.quantity_product_uom - o.reserved) <> 0;
  UPDATE oom_reserve r
     SET quant_id = (SELECT q.id FROM stock_quant q
                      WHERE q.product_id = r.product_id AND q.location_id = r.location_id
                        AND q.lot_id IS NOT DISTINCT FROM r.lot_id
                        AND q.package_id IS NOT DISTINCT FROM r.package_id
                        AND q.owner_id IS NOT DISTINCT FROM r.owner_id
                      ORDER BY q.reserved_quantity DESC, q.id LIMIT 1);
  UPDATE stock_quant q
     SET reserved_quantity = coalesce(q.reserved_quantity, 0) + r.delta
    FROM oom_reserve r WHERE r.quant_id = q.id;

  SELECT string_agg(DISTINCT p.id::text, ', ') INTO ids
    FROM oom_reserve r CROSS JOIN LATERAL unnest(r.pickings) AS p(id) WHERE r.quant_id IS NULL;
  IF ids IS NOT NULL THEN
    RAISE WARNING 'open_transfers_17: check these open transfers by hand, more is done on them than there is stock (0: not on a transfer): ids %', ids;
  END IF;
END
$oom$;
