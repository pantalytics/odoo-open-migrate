-- Invented demo rows. Every date hangs on today, so the check holds on any day.
UPDATE res_currency SET active = true WHERE name = 'EUR';
CREATE FUNCTION pg_temp.m(n int) RETURNS date LANGUAGE sql AS  -- n months from the 10th of this month
  $$ SELECT (date_trunc('month', CURRENT_DATE) + interval '9 days' + n * interval '1 month')::date $$;

INSERT INTO res_partner (id, name, complete_name, active, autopost_bills, commercial_partner_id, type, lang)
SELECT i, n, n, true, 'ask', i, 'contact', 'en_US' FROM (VALUES (901, 'Harbour Bakery'),
  (902, 'Harbour Bakery, Invoices'), (903, 'Fern Street Cycles')) v(i, n);

INSERT INTO product_template (id, uom_id, type, service_tracking, name, categ_id, active, sale_ok, invoice_policy, list_price)
SELECT i, 1, 'service', 'no', jsonb_build_object('en_US', n), NULL, true, true, p, 99 FROM (VALUES
  (901, 'Support plan', 'order'), (902, 'Hosting', 'order'), (903, 'Set-up day', 'order'),
  (904, 'Metered hours', 'delivery')) v(i, n, p);
INSERT INTO product_product (id, product_tmpl_id, active) SELECT i, i, true FROM generate_series(901, 904) i;
INSERT INTO product_taxes_rel (prod_id, tax_id)
SELECT t.id, x.id FROM product_template t, account_tax x
WHERE t.id BETWEEN 901 AND 904 AND x.type_tax_use = 'sale' AND x.amount = 15;

CREATE TEMP TABLE o (id int, name text, state text, sub text, plan int, start date, nxt date, fin date,
  parent int, origin int, token int, reason int);
INSERT INTO o VALUES
 (901, 'S901', 'sale', '3_progress', 1, pg_temp.m(-2), pg_temp.m(1), NULL, NULL, NULL, 7, NULL),
 (902, 'S902', 'sale', '3_progress', 2, pg_temp.m(-12), CURRENT_DATE, NULL, NULL, NULL, NULL, NULL),
 (903, 'S903', 'sale', '4_paused', 1, pg_temp.m(-5), pg_temp.m(-1), NULL, NULL, NULL, NULL, NULL),
 (904, 'S904', 'sale', '6_churn', 1, pg_temp.m(-9), pg_temp.m(-3), pg_temp.m(-3) - 1, NULL, NULL, NULL, 1),
 (905, 'S905', 'sale', '5_renewed', 3, pg_temp.m(-11), pg_temp.m(1), NULL, NULL, NULL, NULL, NULL),
 (906, 'S906', 'sale', '3_progress', 3, pg_temp.m(1), pg_temp.m(1), NULL, 905, 905, NULL, NULL),
 (907, 'S907', 'sale', '7_upsell', 1, pg_temp.m(-1), pg_temp.m(1), NULL, 901, 901, NULL, NULL),
 (908, 'S908', 'draft', '2_renewal', 1, NULL, NULL, NULL, 901, 901, NULL, NULL),
 (909, 'S909', 'draft', '1_draft', 2, NULL, NULL, NULL, NULL, NULL, NULL, NULL),
 (910, 'S910', 'sale', '3_progress', 1, pg_temp.m(-4), NULL, NULL, NULL, NULL, NULL, NULL),
 (911, 'S911', 'sale', '3_progress', 1, pg_temp.m(-4), pg_temp.m(-1), NULL, NULL, NULL, NULL, NULL),
 (912, 'S912', 'sale', '3_progress', 1, pg_temp.m(-11), pg_temp.m(1), pg_temp.m(1) - 1, NULL, NULL, NULL, NULL),
 (913, 'S913', 'sale', '3_progress', 1, pg_temp.m(-1), pg_temp.m(1), pg_temp.m(2) + 5, NULL, NULL, NULL, NULL),
 (914, 'S914', 'sale', '3_progress', 1, pg_temp.m(-5), pg_temp.m(-3), NULL, NULL, NULL, NULL, NULL),
 (915, 'S915', 'sale', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);

INSERT INTO sale_order (id, name, state, company_id, partner_id, partner_invoice_id, partner_shipping_id, date_order,
  currency_id, user_id, payment_term_id, client_order_ref, invoice_status, create_uid, create_date, write_uid, write_date, currency_rate)
SELECT id, name, state, 1, CASE WHEN id < 910 THEN 901 ELSE 903 END, CASE WHEN id < 910 THEN 902 ELSE 903 END,
  CASE WHEN id < 910 THEN 901 ELSE 903 END, coalesce(start, CURRENT_DATE) + interval '9 hours',
  (SELECT id FROM res_currency WHERE name = CASE WHEN o.id = 902 THEN 'EUR' ELSE 'USD' END), 2,
  (SELECT min(id) FROM account_payment_term WHERE name->>'en_US' = '15 Days'),
  CASE WHEN id = 901 THEN 'PO 77' END, 'to invoice', 2, coalesce(start, CURRENT_DATE) + interval '8 hours', 2,
  coalesce(start, CURRENT_DATE) + interval '8 hours', 1 FROM o;

INSERT INTO sale_order_line (id, order_id, company_id, currency_id, state, sequence, product_id, product_uom_id, name,
  product_uom_qty, price_unit, discount, qty_invoiced, qty_to_invoice, invoice_status, customer_lead)
SELECT v.id, v.ord, 1, s.currency_id, s.state, 10, v.prod, coalesce(v.uom, 1), v.name, v.qty, v.price, v.disc, v.inv, 0, 'to invoice', 0
FROM (VALUES
  (9011, 901, 901, 'Support plan, gold', 3, 40, 10, 9, NULL), (9012, 901, 903, 'Set-up day', 1, 600, 0, 0, NULL),
  (9021, 902, 902, 'Hosting, a year', 2, 120.5, 0, 0, NULL), (9031, 903, 901, 'Support plan', 1, 50, 0, 1, NULL),
  (9041, 904, 901, 'Support plan', 1, 50, 0, 6, NULL), (9051, 905, 902, 'Hosting', 1, 30, 0, 4, NULL),
  (9061, 906, 902, 'Hosting', 1, 33, 0, 0, NULL), (9071, 907, 901, 'Support plan, one more', 1, 40, 60, 0, NULL),
  (9081, 908, 901, 'Support plan, gold', 4, 45, 0, 0, NULL), (9091, 909, 901, 'Support plan', 1, 500, 0, 0, NULL),
  (9101, 910, 901, 'Support plan', 1, 50, 0, 1, NULL), (9111, 911, 901, 'Support plan', 1, 50, 0, 1, NULL),
  (9121, 912, 901, 'Support plan', 1, 50, 0, 12, NULL), (9131, 913, 901, 'Support plan', 1, 50, 0, 1, NULL),
  (9141, 914, 904, 'Metered hours', 1, 70, 0, 2, 3), (9151, 915, 903, 'Set-up day', 1, 600, 0, 0, NULL)
) v(id, ord, prod, name, qty, price, disc, inv, uom) JOIN sale_order s ON s.id = v.ord;
INSERT INTO account_tax_sale_order_line_rel (sale_order_line_id, account_tax_id)
SELECT l.id, x.id FROM sale_order_line l, account_tax x
WHERE l.id > 9000 AND l.id != 9131 AND x.type_tax_use = 'sale' AND x.amount = 15;

-- invoices the subscriptions had: (order line, state)
CREATE TEMP TABLE i AS SELECT 9000 + row_number() OVER () AS id, * FROM (VALUES
  (9011, 'posted'), (9011, 'posted'), (9031, 'posted'), (9051, 'posted'), (9101, 'posted'),
  (9111, 'posted'), (9111, 'draft')) v(line, state);
INSERT INTO account_move (id, journal_id, company_id, currency_id, state, move_type, auto_post, date, invoice_date, partner_id, name)
SELECT i.id, j.id, 1, s.currency_id, i.state, 'out_invoice', 'no', CURRENT_DATE - 40, CURRENT_DATE - 40, 901, 'OLD/' || i.id
FROM i JOIN sale_order_line l ON l.id = i.line JOIN sale_order s ON s.id = l.order_id JOIN account_journal j ON j.code = 'INV';
INSERT INTO account_move_line (id, move_id, company_id, currency_id, display_type, account_id, product_id, quantity, price_unit, name)
SELECT i.id, i.id, 1, l.currency_id, 'product', a.id, l.product_id, l.product_uom_qty, l.price_unit, l.name
FROM i JOIN sale_order_line l ON l.id = i.line
JOIN (SELECT min(id) AS id FROM account_account WHERE account_type = 'income') a ON true;
INSERT INTO sale_order_line_invoice_rel (order_line_id, invoice_line_id) SELECT line, id FROM i;
SELECT setval('sale_order_id_seq', 10000), setval('sale_order_line_id_seq', 10000), setval('account_move_id_seq', 10000),
  setval('account_move_line_id_seq', 10000), setval('product_template_id_seq', 1000), setval('product_product_id_seq', 1000),
  setval('res_partner_id_seq', 1000);

CREATE TABLE oom_enterprise.e_sale_order AS SELECT id, sub IS NOT NULL AS is_subscription, sub AS subscription_state,
  plan AS plan_id, start AS start_date, nxt AS next_invoice_date, fin AS end_date, parent AS subscription_id,
  origin AS origin_order_id, token AS payment_token_id, reason AS close_reason_id FROM o;
SELECT oom_enterprise.keep('sale_order', 'columns');
CREATE TABLE oom_enterprise.e_product_template AS
  SELECT id, id IN (901, 902, 904) AS recurring_invoice FROM product_template;
SELECT oom_enterprise.keep('product_template', 'columns');
CREATE TABLE oom_enterprise.e_sale_subscription_plan (id int, name jsonb, active bool, billing_period_value int,
  billing_period_unit text, billing_first_day bool);
INSERT INTO oom_enterprise.e_sale_subscription_plan VALUES (1, '{"en_US": "Monthly"}', true, 1, 'month', false),
  (2, '{"en_US": "Yearly"}', true, 1, 'year', false), (3, '{"en_US": "Quarterly"}', true, 3, 'month', true);
SELECT oom_enterprise.keep('sale_subscription_plan');
CREATE TABLE oom_enterprise.e_sale_order_close_reason (id int, name jsonb);
INSERT INTO oom_enterprise.e_sale_order_close_reason VALUES (1, '{"en_US": "Moved to another supplier"}');
SELECT oom_enterprise.keep('sale_order_close_reason');
CREATE TABLE oom_enterprise.e_sale_order_log (id int, order_id int, event_type text, event_date date, effective_date date);
INSERT INTO oom_enterprise.e_sale_order_log VALUES (1, 904, '0_creation', pg_temp.m(-9), NULL),
  (2, 904, '2_churn', pg_temp.m(-3), NULL);
SELECT oom_enterprise.keep('sale_order_log');
