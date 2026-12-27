-- Invented demo rows. Every date hangs on today, so the check holds on any day.
SET search_path = oom_enterprise, public;
SELECT account(900 + i, 'Transfer account ' || i, CASE WHEN i IN (1, 2, 3) THEN 'expense' ELSE 'asset_current' END)
  FROM generate_series(1, 16) i;
INSERT INTO res_partner (id, name, active, autopost_bills, commercial_partner_id, complete_name) VALUES
  (901, 'Demo North', true, 'ask', 901, 'Demo North'), (902, 'Demo South', true, 'ask', 902, 'Demo South');
INSERT INTO account_analytic_plan (id, name, parent_path, default_applicability) SELECT 901, '{"en_US": "Demo"}', '901/', '"optional"'
  WHERE NOT EXISTS (SELECT FROM account_analytic_plan);
INSERT INTO account_analytic_account (id, name, plan_id, active, company_id)
  SELECT 901, '{"en_US": "Van 1"}', min(id), true, 1 FROM account_analytic_plan;

CREATE TABLE e_account_transfer_model (id int, name text, journal_id int, frequency text, state text, date_start date,
  date_stop date, active bool, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
CREATE TABLE e_account_transfer_model_line (id int, transfer_model_id int, account_id int, percent float, sequence int,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
CREATE TABLE e_account_model_rel (account_transfer_model_id int, account_account_id int);
CREATE TABLE e_account_transfer_model_line_res_partner_rel (account_transfer_model_line_id int, res_partner_id int);
CREATE TABLE e_account_analytic_account_account_transfer_model_line_rel (account_transfer_model_line_id int, account_analytic_account_id int);
CREATE TABLE e_account_move (id int, transfer_model_id int);
SELECT keep(t) FROM unnest(ARRAY['account_transfer_model', 'account_transfer_model_line']) t;
SELECT keep('account_move', 'columns');
SELECT keep(t, 'rel') FROM unnest(ARRAY['account_model_rel', 'account_transfer_model_line_res_partner_rel',
  'account_analytic_account_account_transfer_model_line_rel']) t;

INSERT INTO fields (model, name, ttype, relation, link, link_from, link_to) VALUES
 ('account.transfer.model', 'account_ids', 'many2many', 'account.account', 'account_model_rel', 'account_transfer_model_id', 'account_account_id'),
 ('account.transfer.model.line', 'partner_ids', 'many2many', 'res.partner', 'account_transfer_model_line_res_partner_rel',
  'account_transfer_model_line_id', 'res_partner_id'),
 ('account.transfer.model.line', 'analytic_account_ids', 'many2many', 'account.analytic.account',
  'account_analytic_account_account_transfer_model_line_rel', 'account_transfer_model_line_id', 'account_analytic_account_id');

INSERT INTO e_account_transfer_model SELECT v.id, v.name, (SELECT id FROM account_journal WHERE code = 'MISC'), v.every,
  v.state, month(v.start) + 1, month(v.stop), true, 2, '2024-03-01 09:00', 2, '2024-03-02 09:00'
FROM (VALUES
 -- 1 moved three months, and a draft waits for the fourth. 2 never ran. 3 is off. 4 has filters.
 -- 5 has rounding of its own. 6 moves the account of 1 too. 7 has the account on both sides.
 -- 8 moved half where its line says all. 9 has a filter and no percentage.
 (1, 'Rent', 'month', 'in_progress', -5, NULL::int),
 (2, 'New one', 'quarter', 'in_progress', -1, NULL),
 (3, 'Off', 'year', 'disabled', -14, -2),
 (4, 'Per van', 'month', 'in_progress', -5, NULL),
 (5, 'Thirds', 'month', 'in_progress', -5, NULL),
 (6, 'Twice', 'month', 'in_progress', -5, NULL),
 (7, 'Round', 'month', 'disabled', -5, NULL),
 (8, 'Half', 'month', 'in_progress', -5, NULL),
 (9, 'Nought', 'month', 'in_progress', -5, NULL)) v(id, name, every, state, start, stop);
INSERT INTO e_account_model_rel VALUES (1, 904), (2, 905), (3, 906), (4, 907), (5, 908), (6, 904), (7, 909), (8, 909), (9, 909);
INSERT INTO e_account_transfer_model_line SELECT id, model, account, percent, id, 2, '2024-03-01 09:00', 2, '2024-03-01 09:00'
FROM (VALUES (11, 1, 910, 60.0), (12, 1, 911, 25.0), (13, 1, 912, 0), (21, 2, 910, 100), (31, 3, 910, 50), (41, 4, 913, 100),
 (42, 4, 914, 100), (43, 4, 915, 50), (51, 5, 910, 33.33), (52, 5, 911, 33.33), (53, 5, 912, 33.34), (61, 6, 912, 10), (71, 7, 909, 10),
 (81, 8, 910, 100), (91, 9, 910, 0))
 v(id, model, account, percent);
INSERT INTO e_account_transfer_model_line_res_partner_rel VALUES (41, 901), (81, 901), (91, 901);
INSERT INTO e_account_analytic_account_account_transfer_model_line_rel VALUES (42, 901);

-- What is booked on them: 1000 in the middle of every month, before and after today. The cash is on 916
SELECT entry(20000 + 100 * a + m, month(m) - 14, 'posted', jsonb_build_array(jsonb_build_array(a,
    CASE a WHEN 908 THEN 100.01 ELSE 1000 END, CASE WHEN a = 909 OR a = 907 AND m % 2 = 0 THEN '{"partner": 901}'::jsonb
    WHEN a = 907 THEN '{"analytic": {"901": 100}}'::jsonb ELSE '{}'::jsonb END),
    jsonb_build_array(916, CASE a WHEN 908 THEN -100.01 ELSE -1000 END)))
  FROM generate_series(904, 909) a, generate_series(0, 11) m;
SELECT entry(30000 + 100 * a + m, month(-m) - 14, 'posted', jsonb_build_array(jsonb_build_array(a,
    CASE a WHEN 908 THEN 100.01 ELSE 1000 END, CASE WHEN a = 909 OR a = 907 AND m % 2 = 0 THEN '{"partner": 901}'::jsonb
    WHEN a = 907 THEN '{"analytic": {"901": 100}}'::jsonb ELSE '{}'::jsonb END),
    jsonb_build_array(916, CASE a WHEN 908 THEN -100.01 ELSE -1000 END)))
  FROM generate_series(904, 909) a, generate_series(1, 6) m;
-- 400 was booked in the month that 1 had moved already
SELECT entry(40000, month(-4) - 3, 'posted', '[[904, 400], [916, -400]]');

-- What Enterprise moved: months -4, -3 and -2 posted, -1 a draft
SELECT entry(41000 + m, month(-m), CASE m WHEN 1 THEN 'draft' ELSE 'posted' END, '[[904, -850], [910, 600], [911, 250]]')
  FROM generate_series(1, 4) m;
SELECT entry(42000 + m, month(-m), 'posted', CASE m % 2 WHEN 0 THEN '[[907, -1000], [913, 1000]]'
  ELSE '[[907, -1000], [914, 1000]]' END::jsonb) FROM generate_series(1, 4) m;
SELECT entry(43000 + m, month(-m), 'posted', '[[908, -100.01], [910, 33.34], [911, 33.33], [912, 33.34]]') FROM generate_series(1, 4) m;
SELECT entry(44000 + m, month(-m), 'posted', '[[909, -500], [910, 500]]') FROM generate_series(1, 4) m;
INSERT INTO e_account_move SELECT 40000 + 1000 * g + m, CASE g WHEN 1 THEN 1 WHEN 2 THEN 4 WHEN 3 THEN 5 ELSE 8 END
  FROM generate_series(1, 4) g, generate_series(1, 4) m;
-- the first of those months is closed
UPDATE res_company SET fiscalyear_lock_date = month(-4) WHERE id = 1;
SELECT setval('res_partner_id_seq', 1000), setval('account_analytic_account_id_seq', 1000);
SELECT books();
