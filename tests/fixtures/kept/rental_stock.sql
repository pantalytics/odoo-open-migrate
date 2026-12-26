-- Rentals with serial numbers and stock moves, and what the website had, as strip.sql leaves them. Every name is invented.
-- try_load.py rental --then rental_orders --then rental_stock --then rental_website --fixture rental_stock --install pan_rental_stock,pan_website_rental
INSERT INTO res_partner (id, name, complete_name, active, type, is_company, commercial_partner_id, autopost_bills)
VALUES (9002, 'Customer', 'Customer', true, 'contact', true, 9002, 'ask');
CREATE TEMP TABLE unit AS SELECT (SELECT res_id FROM ir_model_data WHERE module = 'uom' AND name = 'product_uom_unit') AS one,
  (SELECT res_id FROM ir_model_data WHERE module = 'uom' AND name = 'product_uom_dozen') AS dozen, currency_id AS money,
  (SELECT lot_stock_id FROM stock_warehouse ORDER BY id LIMIT 1) AS shelf, (SELECT min(id) FROM stock_picking_type WHERE code = 'outgoing') AS kind FROM res_company WHERE id = 1;
INSERT INTO stock_location (id, name, complete_name, usage, company_id, parent_path, active) VALUES (9050, 'Rental', 'Rental', 'internal', 1, '9050/', true);
INSERT INTO product_template (id, uom_id, type, is_storable, tracking, service_tracking, name, active, sale_ok, invoice_policy, list_price, base_unit_count, publish_date)
SELECT i, one, 'consu', true, tracking, 'no', jsonb_build_object('en_US', name), true, true, 'order', 100, 0, now()
  FROM unit, (VALUES (9501, 'Drill', 'serial'), (9502, 'Chair', 'none'), (9503, 'Paint', 'lot'), (9504, 'Saw', 'serial')) v(i, name, tracking);
INSERT INTO product_product (id, product_tmpl_id, active, base_unit_count) SELECT id, id, true, 0 FROM product_template WHERE id BETWEEN 9501 AND 9504;
INSERT INTO stock_lot (id, name, product_id, company_id)
SELECT i, 'D-' || i, 9501, 1 FROM generate_series(9301, 9320) i UNION ALL VALUES (9331, 'P-1', 9503, 1), (9332, 'P-2', 9503, 1), (9341, 'S-1', 9504, 1);

CREATE TABLE oom_enterprise.e_res_company (id int, rental_loc_id int, padding_time float, renting_forbidden_mon bool, renting_forbidden_sun bool,
  renting_minimal_time_duration int, renting_minimal_time_unit text);
INSERT INTO oom_enterprise.e_res_company VALUES (1, 9050, 0, false, true, 2, 'week');
SELECT oom_enterprise.keep('res_company', 'columns');
CREATE TABLE oom_enterprise.e_website (id int, tz text);
INSERT INTO oom_enterprise.e_website SELECT id, 'Europe/Brussels' FROM website;
SELECT oom_enterprise.keep('website', 'columns');
CREATE TABLE oom_enterprise.e_product_template (id int, rent_ok bool);
INSERT INTO oom_enterprise.e_product_template SELECT id, true FROM product_template WHERE id BETWEEN 9501 AND 9504;
SELECT oom_enterprise.keep('product_template', 'columns');

CREATE TEMP TABLE line AS SELECT * FROM (VALUES
  (1, 'sale', -3, 4, 9501, 3, 3, 1),   -- three on one move, one is back
  (2, 'sale', -3, 4, 9502, 5, 5, 2),   -- no numbers, in two moves
  (3, 'sale', -3, 4, 9504, 1, 1, 0),   -- Inventory never knew
  (4, 'sale', -3, 4, 9501, 1, 1, 0),   -- the wrong one went out first
  (5, 'sale', -3, 4, 9501, 2, 2, 1),   -- out and in more often than the order says
  (6, 'sale', -3, 4, 9503, 10, 10, 3), -- two lots on one move
  (7, 'sale', 3, 6, 9501, 2, 0, 0),    -- reserved, with a transfer to do
  (8, 'sale', -9, -6, 9501, 2, 2, 2),  -- all back, nobody wrote down which
  (9, 'draft', 3, 6, 9501, 1, 0, 0),   -- a quotation with a piece chosen
  (10, 'sale', -3, 4, 9502, 1, 1, 0))  -- a dozen
  v(i, state, a, b, product, qty, picked, back);
CREATE TABLE oom_enterprise.e_sale_order (id int, is_rental_order bool, rental_start_date timestamp, rental_return_date timestamp);
INSERT INTO oom_enterprise.e_sale_order SELECT 9600 + i, true, day + a * interval '1 day', day + b * interval '1 day'
  FROM line, (SELECT date_trunc('day', now() AT TIME ZONE 'utc') + interval '10 hours' AS day) d;
SELECT oom_enterprise.keep('sale_order', 'columns');
INSERT INTO sale_order (id, name, state, company_id, partner_id, partner_invoice_id, partner_shipping_id, date_order, currency_id, warehouse_id, picking_policy)
SELECT 9600 + i, 'S' || i, state, 1, 9002, 9002, 9002, now(), money, (SELECT min(id) FROM stock_warehouse), 'direct' FROM unit, line;
INSERT INTO sale_order_line (id, order_id, company_id, currency_id, state, product_id, product_uom_id, name, product_uom_qty, qty_delivered,
  qty_delivered_method, price_unit, technical_price_unit, price_subtotal, customer_lead)
SELECT 9800 + i, 9600 + i, 1, money, state, product, CASE WHEN i = 10 THEN line.dozen ELSE one END, 'As it was', qty, picked, 'stock_move', 41.15, 41.15, 41.15 * qty, 0
  FROM (SELECT line.*, unit.* FROM line, unit) line;
CREATE TABLE oom_enterprise.e_sale_order_line (id int, is_rental bool, qty_returned numeric);
INSERT INTO oom_enterprise.e_sale_order_line SELECT 9800 + i, true, back FROM line;
SELECT oom_enterprise.keep('sale_order_line', 'columns');
CREATE TABLE oom_enterprise.e_first_rel (l int, s int);
CREATE TABLE oom_enterprise.e_second_rel (l int, s int);
CREATE TABLE oom_enterprise.e_third_rel (l int, s int);
INSERT INTO oom_enterprise.e_first_rel VALUES (9807, 9310), (9807, 9311), (9807, 9312), (9809, 9313), (9809, 9341), (9801, 9301);  -- one too many; of a saw
INSERT INTO oom_enterprise.e_second_rel VALUES (9801, 9301), (9801, 9302), (9801, 9303), (9804, 9305), (9803, 9341);
INSERT INTO oom_enterprise.e_third_rel VALUES (9801, 9302);
SELECT oom_enterprise.keep('first_rel', 'pairs'), oom_enterprise.keep('second_rel', 'pairs'), oom_enterprise.keep('third_rel', 'pairs');
INSERT INTO oom_enterprise.fields VALUES
 ('sale.order.line', 'reserved_lot_ids', 'many2many', 'stock.lot', 'Reserved', 'base', 'first_rel', 'l', 's'),
 ('sale.order.line', 'pickedup_lot_ids', 'many2many', 'stock.lot', 'Picked up', 'base', 'second_rel', 'l', 's'),
 ('sale.order.line', 'returned_lot_ids', 'many2many', 'stock.lot', 'Returned', 'base', 'third_rel', 'l', 's');

-- The moves: (move, line, out or back, hours ago, [(lot, quantity)], state), each line of a move with its lot.
CREATE TEMP TABLE went AS SELECT * FROM (VALUES
  (1, 1, 'out', 70, 9301, 1), (1, 1, 'out', 70, 9302, 1), (1, 1, 'out', 70, 9303, 1), (2, 1, 'back', 20, 9302, 1),
  (3, 2, 'out', 70, NULL, 3), (4, 2, 'out', 60, NULL, 2), (5, 2, 'back', 10, NULL, 2),
  (6, 4, 'out', 70, 9304, 1), (7, 4, 'back', 69, 9304, 1), (8, 4, 'out', 68, 9305, 1),
  (9, 5, 'out', 70, 9306, 1), (9, 5, 'out', 70, 9307, 1), (10, 5, 'back', 50, 9306, 1), (11, 5, 'out', 40, 9306, 1), (12, 5, 'back', 30, 9306, 1),
  (13, 6, 'out', 70, 9331, 4), (13, 6, 'out', 70, 9332, 6), (14, 6, 'back', 5, 9331, 3), (15, 10, 'out', 70, NULL, 12)) v(m, l, way, ago, lot, n);
INSERT INTO stock_picking (id, name, picking_type_id, location_id, location_dest_id, move_type, state, company_id, sale_id, scheduled_date)
SELECT 9401, 'WH/OUT/1', kind, shelf, 9050, 'direct', 'assigned', 1, 9607, now() FROM unit;
INSERT INTO stock_move (id, company_id, product_id, product_uom, location_id, location_dest_id, procure_method, state, date, sale_line_id,
  product_uom_qty, product_qty, quantity, value, picked, reference)
SELECT 9100 + m, 1, product, one, CASE way WHEN 'out' THEN shelf ELSE 9050 END, CASE way WHEN 'out' THEN 9050 ELSE shelf END, 'make_to_stock', 'done',
       now() AT TIME ZONE 'utc' - ago * interval '1 hour', 9800 + l, sum(n), sum(n), sum(n), CASE m WHEN 1 THEN 100 ELSE 0 END, true, 'WH/' || m
  FROM went JOIN line ON line.i = went.l, unit GROUP BY m, l, product, one, way, shelf, ago;
INSERT INTO stock_move (id, company_id, product_id, product_uom, location_id, location_dest_id, procure_method, state, date, sale_line_id,
  product_uom_qty, product_qty, quantity, picked, picking_id) SELECT 9150, 1, 9501, one, shelf, 9050, 'make_to_stock', 'assigned', now(), 9807, 2, 2, 2, false, 9401 FROM unit;
INSERT INTO stock_move_line (id, move_id, company_id, product_id, product_uom_id, location_id, location_dest_id, lot_id, quantity, quantity_product_uom, date, state, picked)
SELECT 9200 + row_number() OVER (ORDER BY m, lot), m.id, 1, m.product_id, m.product_uom, m.location_id, m.location_dest_id, w.lot, w.n, w.n, m.date, 'done', true
  FROM went w JOIN stock_move m ON m.id = 9100 + w.m;
INSERT INTO stock_move_line (id, move_id, picking_id, company_id, product_id, product_uom_id, location_id, location_dest_id, lot_id, quantity, quantity_product_uom, date, state, picked)
SELECT 9290 + i, 9150, 9401, 1, 9501, one, shelf, 9050, 9309 + i, 1, 1, now(), 'assigned', false FROM unit, generate_series(1, 2) i;
-- What is where: ten drills each with their number, 50 chairs of which 15 are away, paint, and a saw that Inventory has on the shelf.
INSERT INTO stock_quant (product_id, location_id, lot_id, company_id, quantity, reserved_quantity, in_date)
SELECT 9501, CASE WHEN i IN (9301, 9303, 9305, 9307) THEN 9050 ELSE shelf END, i, 1, 1, CASE WHEN i IN (9310, 9311) THEN 1 ELSE 0 END, now() FROM unit, generate_series(9301, 9320) i
UNION ALL SELECT 9502, shelf, NULL, 1, 35, 0, now() FROM unit UNION ALL SELECT 9502, 9050, NULL, 1, 15, 0, now() FROM unit
UNION ALL SELECT 9503, shelf, 9331, 1, 9, 0, now() FROM unit UNION ALL SELECT 9503, 9050, 9331, 1, 1, 0, now() FROM unit
UNION ALL SELECT 9503, 9050, 9332, 1, 6, 0, now() FROM unit UNION ALL SELECT 9504, shelf, 9341, 1, 1, 0, now() FROM unit;
CREATE TABLE before_quants AS SELECT id, product_id, location_id, lot_id, quantity FROM stock_quant;
CREATE TABLE before_moves AS SELECT id, product_uom_qty, product_qty, quantity, value, state FROM stock_move;
