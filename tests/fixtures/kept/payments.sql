-- Invented demo rows. Every date hangs on today, so the check holds on any day.
INSERT INTO res_partner (id, name, complete_name, active, autopost_bills, commercial_partner_id, type, email)
SELECT i, n, n, true, 'ask', i, 'contact', m FROM (VALUES (901, 'Harbour Bakery', 'bakery@example.com'),
  (902, 'Fern Street Cycles', 'cycles@example.com'), (903, 'Steel Supply', NULL)) v(i, n, m);

-- 9001 was reminded once and is unpaid, 9002 was reminded twice, 9003 was reminded and is paid, 9004 never
CREATE TEMP TABLE i (id int, partner int, age int, amount numeric, paid bool, level int);
INSERT INTO i VALUES (9001, 901, 40, 100, false, 11), (9002, 902, 90, 200, false, 12), (9003, 901, 60, 300, true, 11),
  (9004, 902, 20, 400, false, NULL);
INSERT INTO account_move (id, name, journal_id, company_id, currency_id, state, move_type, auto_post, date, invoice_date,
  invoice_date_due, partner_id, commercial_partner_id, amount_total, amount_residual, payment_state, sequence_prefix, sequence_number)
SELECT i.id, 'INV/' || i.id, j.id, 1, c.currency_id, 'posted', 'out_invoice', 'no', CURRENT_DATE - age, CURRENT_DATE - age,
  CURRENT_DATE - age, partner, partner, amount, CASE WHEN paid THEN 0 ELSE amount END, CASE WHEN paid THEN 'paid' ELSE 'not_paid' END, 'INV/', i.id
FROM i, res_company c, account_journal j WHERE c.id = 1 AND j.code = 'INV';
INSERT INTO account_move_line (id, move_id, company_id, journal_id, currency_id, company_currency_id, display_type, parent_state,
  date, date_maturity, move_name, partner_id, account_id, name, debit, credit, balance, amount_currency, amount_residual, amount_residual_currency, reconciled)
SELECT i.id * 10 + s.n, i.id, 1, m.journal_id, m.currency_id, m.currency_id, s.display, 'posted', m.date, m.date, m.name, i.partner,
  s.account, 'Work', greatest(s.sign, 0) * amount, greatest(-s.sign, 0) * amount, s.sign * amount, s.sign * amount,
  CASE WHEN s.sign = 1 AND NOT paid THEN amount ELSE 0 END, CASE WHEN s.sign = 1 AND NOT paid THEN amount ELSE 0 END, s.sign = 1 AND paid
FROM i JOIN account_move m ON m.id = i.id CROSS JOIN LATERAL (VALUES
  (1, 1, 'payment_term', (SELECT id FROM account_account WHERE code_store->>'1' = '121000')),
  (2, -1, 'product', (SELECT id FROM account_account WHERE code_store->>'1' = '400000'))) s(n, sign, display, account);

-- 9005 is in a currency of twice the company's: 60 there is 30 here, and 40 of it is left
INSERT INTO i VALUES (9005, 901, 45, 30, false, 11);
UPDATE res_currency SET active = true WHERE name = 'CHF';
INSERT INTO account_move (id, name, journal_id, company_id, currency_id, state, move_type, auto_post, date, invoice_date,
  invoice_date_due, partner_id, commercial_partner_id, amount_total, amount_residual, payment_state, sequence_prefix, sequence_number)
SELECT 9005, 'INV/9005', journal_id, 1, (SELECT id FROM res_currency WHERE name = 'CHF'), 'posted', 'out_invoice', 'no', CURRENT_DATE - 45,
  CURRENT_DATE - 45, CURRENT_DATE - 45, 901, 901, 60, 40, 'partial', 'INV/', 9005 FROM account_move WHERE id = 9001;
INSERT INTO account_move_line (id, move_id, company_id, journal_id, currency_id, company_currency_id, display_type, parent_state,
  date, date_maturity, move_name, partner_id, account_id, name, debit, credit, balance, amount_currency, amount_residual, amount_residual_currency, reconciled)
SELECT 90050 + id % 10, 9005, 1, journal_id, (SELECT id FROM res_currency WHERE name = 'CHF'), company_currency_id, display_type, 'posted',
  CURRENT_DATE - 45, CURRENT_DATE - 45, 'INV/9005', 901, account_id, 'Work', sign(debit) * 30, sign(credit) * 30, sign(balance) * 30, sign(balance) * 60,
  CASE WHEN balance > 0 THEN 20 ELSE 0 END, CASE WHEN balance > 0 THEN 40 ELSE 0 END, false FROM account_move_line WHERE move_id = 9001;

CREATE TABLE oom_enterprise.e_account_followup_followup_line AS SELECT * FROM (VALUES
  (12, '{"en_US": "Second Reminder"}'::jsonb, 30, 1, true, true, true, false), (11, '{"en_US": "First Reminder"}'::jsonb, 15, 1, true, false, false, true),
  (13, '{"en_US": "Letter"}'::jsonb, 60, 1, false, true, false, false)) v(id, name, delay, company_id, send_email, send_letter, send_sms, create_activity);
SELECT oom_enterprise.keep('account_followup_followup_line');
CREATE TABLE oom_enterprise.e_account_move_line AS SELECT id * 10 + 1 AS id, level AS followup_line_id FROM i;
SELECT oom_enterprise.keep('account_move_line', 'columns');
CREATE TABLE oom_enterprise.e_res_partner AS SELECT * FROM (VALUES
  (901, '{"1": 2}'::jsonb, jsonb_build_object('1', (CURRENT_DATE + 7)::text), '{"1": "automatic"}'::jsonb), (902, NULL, NULL, '{"1": "manual"}'),
  (999, '{"1": 2}', NULL, NULL)) v(id, followup_responsible_id, followup_next_action_date, followup_reminder_type);
SELECT oom_enterprise.keep('res_partner', 'columns');
-- up to 17.0: a row per company
CREATE TABLE oom_enterprise.e_ir_property AS SELECT v.*, NULL::float AS value_float, NULL::int AS value_integer FROM (VALUES
  (1, 1, 'res.partner,903', 'selection', 'manual', NULL, NULL::timestamp, 'followup_reminder_type'),
  (2, 1, 'res.partner,903', 'many2one', NULL, 'res.users,2', NULL, 'followup_responsible_id'),
  (3, 1, 'res.partner,903', 'date', NULL, NULL, CURRENT_DATE + 7, 'followup_next_action_date'),
  (4, 1, NULL, 'selection', 'automatic', NULL, NULL, 'followup_reminder_type'),
  (5, 1, 'res.partner,903', 'char', 'S-1', NULL, NULL, 'support_code'))
  v(id, company_id, res_id, type, value_text, value_reference, value_datetime, field_name);
SELECT oom_enterprise.keep('ir_property', 'rows');

-- two payments in one file, one received in a batch of cheques, one batch that never left
INSERT INTO account_payment (id, name, journal_id, company_id, state, payment_type, partner_type, date, partner_id, currency_id, amount, memo)
SELECT v.id, 'PAY/' || v.id, (SELECT id FROM account_journal WHERE code = 'BNK1'), 1, 'in_process', v.kind, v.who, CURRENT_DATE - 9, v.partner, 1, v.amount, v.memo
FROM (VALUES (9001, 'outbound', 'supplier', 903, 40.5, 'ST-1'), (9002, 'outbound', 'supplier', 903, 59.5, 'ST-2'),
  (9003, 'inbound', 'customer', 901, 25, 'INV 7'), (9004, 'outbound', 'supplier', 903, 12, 'ST-3')) v(id, kind, who, partner, amount, memo);
CREATE TABLE oom_enterprise.e_account_payment AS SELECT * FROM (VALUES (9001, 1), (9002, 1), (9003, 2), (9004, 3), (9999, 1)) v(id, batch_payment_id);
SELECT oom_enterprise.keep('account_payment', 'columns');
CREATE TABLE oom_enterprise.e_account_batch_payment AS SELECT v.*, CURRENT_DATE - 9 AS date, (SELECT id FROM account_journal WHERE code = 'BNK1') AS journal_id,
  2 AS create_uid, '2024-02-03 08:00'::timestamp AS create_date FROM (VALUES
  (1, 'BATCH/OUT/2024/0001', 'sent', 'outbound', 100, 'sct.xml', '2024-02-03'::date), (2, 'BATCH/IN/2024/0001', 'reconciled', 'inbound', 25, NULL, NULL),
  (3, 'BATCH/OUT/2024/0002', 'draft', 'outbound', 12, NULL, NULL), (4, 'BATCH/OUT/2024/0001', 'reconciled', 'outbound', 0, NULL, NULL)
) v(id, name, state, batch_type, amount, export_filename, export_file_create_date);
SELECT oom_enterprise.keep('account_batch_payment');
INSERT INTO ir_attachment (name, type, res_model, res_id, res_field, db_datas, mimetype, company_id)
VALUES ('export_file', 'binary', 'oom:account.batch.payment', 1, 'export_file', '<Document/>'::bytea, 'application/xml', 1);
INSERT INTO mail_message (id, model, res_id, message_type, body, date) VALUES
  (9001, 'oom:account.batch.payment', 1, 'comment', '<p>Uploaded by hand</p>', '2024-02-03 10:00');
CREATE TABLE oom_enterprise.e_sdd_mandate AS SELECT 1 AS id, 'M-1' AS name;
SELECT oom_enterprise.keep('sdd_mandate');

-- budgets: the tables of 17.0, those of 18.0 and those of the reports
INSERT INTO account_analytic_account (id, name, plan_id, company_id, active) SELECT i, jsonb_build_object('en_US', n), (SELECT min(id) FROM account_analytic_plan), 1, true
FROM (VALUES (901, 'Workshop'), (902, 'Shop')) v(i, n);
CREATE TABLE oom_enterprise.e_account_budget_post AS SELECT 1 AS id, 'Wages' AS name, 1 AS company_id UNION ALL SELECT 2, 'Empty', 1;
SELECT oom_enterprise.keep('account_budget_post');
CREATE TABLE oom_enterprise.e_account_budget_rel AS SELECT 1 AS budget_id, (SELECT id FROM account_account WHERE code_store->>'1' = '630000') AS account_id;
SELECT oom_enterprise.keep('account_budget_rel');
CREATE TABLE oom_enterprise.e_crossovered_budget AS SELECT 1 AS id, 'Budget 2024' AS name, 2 AS user_id, '2024-01-01'::date AS date_from,
  '2024-12-31'::date AS date_to, 'validate' AS state, 1 AS company_id;
SELECT oom_enterprise.keep('crossovered_budget');
CREATE TABLE oom_enterprise.e_crossovered_budget_lines AS SELECT v.*, '2024-01-01'::date AS date_from, '2024-12-31'::date AS date_to, 1 AS crossovered_budget_id
FROM (VALUES (1, 901, 1, -5000.0), (2, 902, NULL, -10.0)) v(id, analytic_account_id, general_budget_id, planned_amount);
SELECT oom_enterprise.keep('crossovered_budget_lines');
CREATE TABLE oom_enterprise.e_budget_analytic AS SELECT v.*, '2025-01-01'::date AS date_from, '2025-12-31'::date AS date_to, 1 AS company_id
FROM (VALUES (1, 'Costs 2025', 'expense', 'confirmed'), (2, 'Sales 2025', 'revenue', 'done')) v(id, name, budget_type, state);
SELECT oom_enterprise.keep('budget_analytic');
CREATE TABLE oom_enterprise.e_budget_line AS SELECT v.*, NULL::date AS date_from, NULL::date AS date_to
FROM (VALUES (1, 1, 901, 700.0, 902), (2, 1, 902, 300.0, NULL), (3, 2, 902, 2500.0, NULL)) v(id, budget_analytic_id, account_id, budget_amount, x_plan2_id);
SELECT oom_enterprise.keep('budget_line');
CREATE TABLE oom_enterprise.e_account_report_budget AS SELECT 1 AS id, 'Year plan' AS name, 1 AS company_id UNION ALL SELECT 2, 'Mixed', 1;
SELECT oom_enterprise.keep('account_report_budget');
CREATE TABLE oom_enterprise.e_account_report_budget_item AS SELECT v.id, v.budget_id, a.id AS account_id, v.amount, v.date
FROM (VALUES (1, 1, '400000', 900.0, '2025-01-01'::date), (2, 1, '400000', 950.0, '2025-02-01'), (3, 1, '630000', 400.0, '2025-01-31'),
  (4, 2, '630000', 400.0, '2025-01-31'), (5, 2, '630000', -400.0, '2025-02-28')) v(id, budget_id, code, amount, date)
JOIN account_account a ON a.code_store->>'1' = v.code;
SELECT oom_enterprise.keep('account_report_budget_item');
CREATE TABLE oom_enterprise.test_totals AS SELECT account_id, sum(balance) AS balance FROM account_move_line GROUP BY account_id;

-- new records come after the hand-numbered ones
SELECT setval(pg_get_serial_sequence(t, 'id'), 100000) FROM unnest(ARRAY['res_partner', 'account_move', 'account_move_line', 'account_payment', 'mail_message', 'account_analytic_account']) t;
