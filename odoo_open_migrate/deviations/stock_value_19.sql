-- The value of a stock move as Odoo 19 reads it (docs/spikes/hop_18_19.md).
--
-- 18.0 keeps the value in stock.valuation.layer, negative for goods that leave.
-- 19.0 keeps it on the move, always positive, and takes the sign from is_in and
-- is_out. OpenUpgrade copies the sum with its sign: the cost of a later invoice and
-- the value of a return then come out negative.
--
-- 1. An outgoing move gets the opposite of its layers.
-- 2. FIFO: what is left of a receipt is worth the same share of the move's value in
--    19.0. Where 18.0 has another value for it (a manual revaluation, a landed cost
--    on goods partly gone), the move gets the value that gives the same.
DO $oom$
DECLARE
  outgoing bigint;
  fifo bigint := 0;
BEGIN
  IF to_regclass('stock_valuation_layer') IS NULL THEN
    RETURN;  -- no stock valuation in this database
  END IF;

  UPDATE stock_move m SET value = -l.value
    FROM (SELECT stock_move_id, sum(value) AS value FROM stock_valuation_layer
           WHERE stock_move_id IS NOT NULL GROUP BY 1) l
   WHERE l.stock_move_id = m.id AND m.is_out AND NOT coalesce(m.is_in, false)
     AND m.value IS DISTINCT FROM -l.value;
  GET DIAGNOSTICS outgoing = ROW_COUNT;

  WITH fallback AS (
    SELECT d.company_id, d.json_value::jsonb #>> '{}' AS method
      FROM ir_default d JOIN ir_model_fields f ON f.id = d.field_id
     WHERE f.model = 'product.category' AND f.name = 'property_cost_method'
       AND d.user_id IS NULL AND d.condition IS NULL
  ), layers AS (
    SELECT stock_move_id, sum(quantity) AS quantity,
           sum(remaining_qty) AS left_qty, sum(remaining_value) AS left_value
      FROM stock_valuation_layer
     WHERE stock_move_id IS NOT NULL GROUP BY 1
  ), wanted AS (
    SELECT m.id, l.left_value / l.left_qty * l.quantity AS value
      FROM layers l
      JOIN stock_move m ON m.id = l.stock_move_id AND m.is_in
      JOIN product_product p ON p.id = m.product_id
      JOIN product_template t ON t.id = p.product_tmpl_id
      LEFT JOIN product_category c ON c.id = t.categ_id
     WHERE l.quantity > 0 AND l.left_qty > 0
       AND coalesce(c.property_cost_method ->> m.company_id::text,
                    (SELECT method FROM fallback WHERE company_id = m.company_id LIMIT 1),
                    (SELECT method FROM fallback WHERE company_id IS NULL LIMIT 1),
                    'standard') = 'fifo'
  )
  UPDATE stock_move m SET value = w.value FROM wanted w
   WHERE w.id = m.id AND abs(coalesce(m.value, 0) - w.value) >= 0.01;
  GET DIAGNOSTICS fifo = ROW_COUNT;

  RAISE NOTICE 'stock_value_19: % outgoing moves, % FIFO receipts', outgoing, fifo;
END $oom$;
