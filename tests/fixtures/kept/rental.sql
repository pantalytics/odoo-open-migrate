-- Rental's periods, prices and orders without Inventory, as strip.sql leaves them. Every name is invented.
-- try_load.py rental --then rental_orders --install pan_rental
INSERT INTO res_partner (id, name, complete_name, active, type, is_company, commercial_partner_id, autopost_bills)
VALUES (9001, 'Branch', 'Branch', true, 'contact', true, 9001, 'ask'), (9002, 'Customer', 'Customer', true, 'contact', true, 9002, 'ask');
CREATE TEMP TABLE branch AS SELECT * FROM res_company WHERE id = 1;
UPDATE branch SET id = 9002, name = 'Branch', partner_id = 9001, parent_path = '9002/';
INSERT INTO res_company SELECT * FROM branch;
CREATE TEMP TABLE unit AS SELECT (SELECT res_id FROM ir_model_data WHERE module = 'uom' AND name = 'product_uom_unit') AS one,
  (SELECT res_id FROM ir_model_data WHERE module = 'uom' AND name = 'product_uom_dozen') AS dozen,
  (SELECT currency_id FROM res_company WHERE id = 1) AS money, (SELECT min(id) FROM res_currency WHERE id <> (SELECT currency_id FROM res_company WHERE id = 1)) AS other;
INSERT INTO product_template (id, uom_id, type, service_tracking, name, active, sale_ok, invoice_policy, list_price)
SELECT i, one, CASE WHEN i IN (9503, 9504) THEN 'service' ELSE 'consu' END, 'no', jsonb_build_object('en_US', name), i <> 9507, true, 'order', 100
  FROM unit, (VALUES (9501, 'Drill'), (9502, 'Chair'), (9503, 'Transport'), (9504, 'Late'), (9505, 'Tent'), (9506, 'Ladder'), (9507, 'Old saw')) v(i, name);
INSERT INTO product_product (id, product_tmpl_id, active) SELECT id, id, active FROM product_template WHERE id BETWEEN 9501 AND 9507;
INSERT INTO product_product (id, product_tmpl_id, active, combination_indices) VALUES (9515, 9505, true, 'x');
INSERT INTO product_pricelist (id, name, active, currency_id, sequence) SELECT 9701, '{"en_US": "Trade"}'::jsonb, true, money, 1 FROM unit
 UNION ALL SELECT 9702, '{"en_US": "Abroad"}'::jsonb, true, other, 2 FROM unit;

CREATE TABLE oom_enterprise.e_res_company (id int, extra_day float, extra_hour float, extra_product int, min_extra_hour int, padding_time float);
INSERT INTO oom_enterprise.e_res_company VALUES (1, 40, 5, 9504, 2, 3), (9002, NULL, 7, 77777, NULL, NULL);  -- the product is gone
SELECT oom_enterprise.keep('res_company', 'columns');
CREATE TABLE oom_enterprise.e_product_template (id int, rent_ok bool, extra_daily float, extra_hourly jsonb, preparation_time float);
INSERT INTO oom_enterprise.e_product_template VALUES (9501, true, 30, '{"1": 4, "9002": 4}', 1.5), (9502, true, 0, '{"9002": 6, "1": 2}', NULL),
  (9503, false, NULL, NULL, NULL), (9505, true, NULL, NULL, NULL), (9506, true, 1, NULL, NULL), (9507, true, 9, NULL, NULL), (99999, true, 1, NULL, 1);
SELECT oom_enterprise.keep('product_template', 'columns');
CREATE TABLE oom_enterprise.e_sale_temporal_recurrence (id int, name jsonb, unit text, duration int, active bool, overnight bool, pickup_time float,
  return_time float, create_uid int, write_uid int, create_date timestamp, write_date timestamp);
INSERT INTO oom_enterprise.e_sale_temporal_recurrence VALUES
 (1, '{"en_US": "Daily"}', 'day', 1, true, false, 9, 9, 1, 1, '2024-01-02', '2024-01-02'),        -- the shipped Day, whatever its times say
 (2, '{"en_US": "A day too"}', 'day', 1, true, false, NULL, NULL, 1, 1, '2024-01-02', '2024-01-02'),  -- the same once more
 (3, '{"en_US": "Night"}', 'day', 1, true, true, 15, 11, 1, 1, '2024-01-02', '2024-01-02'),       -- other times than the shipped one
 (4, '{"en_US": "Yearly"}', 'year', 1, false, false, NULL, NULL, 1, 1, '2024-01-02', '2024-01-02'),  -- archived
 (5, '{"en_US": "Season"}', 'season', 1, true, false, NULL, NULL, 1, 1, NULL, NULL),              -- no such unit
 (6, '{"en_US": "By the hour at night"}', 'hour', 24, true, true, 15, 11, 1, 1, NULL, NULL),
 (7, '{"en_US": "Whole rental"}', 'day', 0, true, false, NULL, NULL, 1, 1, NULL, NULL);        -- a fixed price
SELECT oom_enterprise.keep('sale_temporal_recurrence');
CREATE TABLE oom_enterprise.e_product_pricing (id int, product_template_id int, recurrence_id int, price numeric, currency_id int, pricelist_id int);
INSERT INTO oom_enterprise.e_product_pricing SELECT id, product, period, price, CASE WHEN abroad THEN other ELSE money END, list FROM unit, (VALUES
 (1, 9501, 1, 25.5, false, NULL), (2, 9501, 3, 12, false, 9701), (3, 9501, 1, 99, true, 9702),   -- in the pricelist's own currency
 (4, 9501, 1, 80, true, NULL), (5, 9501, 2, 80, true, 9701),                                    -- another currency than it should be
 (6, 9505, 1, 50, false, NULL), (7, 9505, 1, 60, false, NULL), (8, 9505, 1, 70, false, NULL),    -- all variants, one, and one that is gone
 (9, 9502, 5, 3, false, NULL), (10, 9502, 1, 2, false, NULL),                                   -- a period that has no place
 (11, 9503, 1, 9, false, NULL), (12, 9507, 4, 365, false, NULL)) v(id, product, period, price, abroad, list);  -- not for rent; all archived
SELECT oom_enterprise.keep('product_pricing');
CREATE TABLE oom_enterprise.e_some_name_rel (left_one int, right_one int);
INSERT INTO oom_enterprise.e_some_name_rel VALUES (7, 9515), (8, 88888);
SELECT oom_enterprise.keep('some_name_rel', 'pairs');
INSERT INTO oom_enterprise.fields VALUES
 ('product.pricing', 'product_variant_ids', 'many2many', 'product.product', 'Variants', 'base', 'some_name_rel', 'left_one', 'right_one');

CREATE TABLE oom_enterprise.e_sale_order (id int, is_rental_order bool, rental_start_date timestamp, rental_return_date timestamp, rental_status text, next_action_date timestamp);
INSERT INTO oom_enterprise.e_sale_order
SELECT 9600 + i, rental, day + a * interval '1 day', day + b * interval '1 day', NULL, NULL
  FROM (SELECT date_trunc('day', now() AT TIME ZONE 'utc') + interval '10 hours' AS day) d, (VALUES
  (1, true, 5, 7), (2, true, 5, 7),            -- a quotation, and reserved
  (3, true, -2, 3), (4, true, -5, -2),         -- a part is out, and late
  (5, true, -9, -6), (6, true, -9, -6),        -- back, with late costs, for one and for two lines
  (7, true, 5, 7), (8, true, NULL, NULL),      -- cancelled; without a period
  (9, true, 3, 3), (10, true, -5, 2),          -- no time at all; cancelled with goods away
  (11, true, 5, 7), (12, true, -5, -3),        -- picked up early; more back than went out
  (13, false, NULL, NULL), (14, NULL, 5, 6)) v(i, rental, a, b);  -- a sale; only its line says it is a rental
SELECT oom_enterprise.keep('sale_order', 'columns');
INSERT INTO sale_order (id, name, state, company_id, partner_id, partner_invoice_id, partner_shipping_id, date_order, currency_id, amount_untaxed, amount_total)
SELECT 9600 + i, 'S' || i, CASE WHEN i IN (1, 9) THEN 'draft' WHEN i IN (7, 10) THEN 'cancel' ELSE 'sale' END, 1, 9002, 9002, 9002, now(), money, 123.45, 149.37
  FROM unit, generate_series(1, 14) i;
CREATE TABLE oom_enterprise.e_sale_order_line (id int, is_rental bool, qty_returned numeric, reservation_begin timestamp);
CREATE TEMP TABLE line AS SELECT * FROM (VALUES
  (1, 1, 9501, 1, 0, true, 0, false), (2, 1, 9503, 1, 0, false, 0, false), (3, 2, 9501, 2, 0, true, NULL, false),
  (4, 3, 9501, 3, 2, true, 1, false), (5, 3, 9502, 2, 1, true, 0.5, true), (6, 3, 9503, 1, 1, false, 0, false),
  (7, 4, 9501, 1, 1, true, 0, false), (8, 5, 9501, 1, 1, true, 1, false), (9, 5, 9504, 1, 0, false, 0, false),
  (10, 6, 9501, 1, 1, true, 1, false), (11, 6, 9502, 4, 4, true, 4, false), (12, 6, 9504, 1, 0, false, 0, false),
  (13, 7, 9501, 1, 0, true, 0, false), (14, 8, 9501, 1, 1, true, 0, false), (15, 9, 9501, 1, 0, true, 0, false),
  (16, 10, 9501, 1, 1, true, 0, false), (17, 11, 9501, 1, 1, true, 0, false), (18, 12, 9501, 1, 1, true, 2, false),
  (19, 13, 9501, 1, 0, false, 0, false), (20, 14, 9501, 1, 0, true, 0, false)) v(i, o, product, qty, picked, rental, back, dozen);
INSERT INTO sale_order_line (id, order_id, company_id, currency_id, state, product_id, product_uom_id, name, product_uom_qty, qty_delivered,
  qty_delivered_method, price_unit, technical_price_unit, price_subtotal, customer_lead)
SELECT 9800 + i, s.id, 1, money, s.state, product, CASE WHEN line.dozen THEN unit.dozen ELSE one END, 'As it was', qty, picked, 'manual', 41.15, 41.15, 41.15 * qty, 0
  FROM unit, line JOIN sale_order s ON s.id = 9600 + o;
INSERT INTO oom_enterprise.e_sale_order_line SELECT 9800 + i, rental, back, NULL FROM line;
SELECT oom_enterprise.keep('sale_order_line', 'columns');
CREATE TABLE before_orders AS SELECT id, amount_untaxed, amount_total, state, invoice_status, write_date FROM sale_order;
CREATE TABLE before_lines AS SELECT id, price_unit, technical_price_unit, price_subtotal, product_uom_qty, qty_delivered, qty_invoiced, name FROM sale_order_line;

-- a shift of Planning for a rented line, as planning_sale.py leaves it, and one on another day
INSERT INTO pan_planning_shift (id, start, stop, company_id, state, sale_line_id, sale_order_id)
SELECT 9000 + n, o.start + n * interval '100 days', o.start + n * interval '100 days' + interval '2 hours', 1, 'draft', l.id, l.order_id
FROM sale_order_line l JOIN LATERAL (SELECT rental_start_date AS start FROM oom_enterprise.e_sale_order WHERE id = l.order_id) o ON true, generate_series(0, 1) n WHERE l.id = 9803;
