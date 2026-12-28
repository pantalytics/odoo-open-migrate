-- Invented demo rows.
-- budgets: the tables of 17.0, those of 18.0 and those of the reports
INSERT INTO account_analytic_account (id, name, plan_id, company_id, active) SELECT i, jsonb_build_object('en_US', n), (SELECT min(id) FROM account_analytic_plan), 1, true
FROM (VALUES (901, 'Workshop'), (902, 'Shop')) v(i, n);
INSERT INTO account_analytic_account (id, name, plan_id, company_id, active) VALUES (903, '{"en_US": "North"}', (SELECT max(id) FROM account_analytic_plan), 1, true);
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
FROM (VALUES (1, 'Costs 2025', 'expense', 'confirmed'), (2, 'Sales 2025', 'revenue', 'done'), (3, 'Costs 2025, first', 'expense', 'revised'), (4, 'All 2025', 'both', 'draft')) v(id, name, budget_type, state);
ALTER TABLE oom_enterprise.e_budget_analytic ADD COLUMN earlier_id int;
UPDATE oom_enterprise.e_budget_analytic SET earlier_id = 3 WHERE id = 1;
SELECT oom_enterprise.keep('budget_analytic');
INSERT INTO oom_enterprise.fields (model, name, ttype, relation) VALUES ('budget.analytic', 'earlier_id', 'many2one', 'budget.analytic');
CREATE TABLE oom_enterprise.e_budget_line AS SELECT v.*, NULL::date AS date_from, NULL::date AS date_to
FROM (VALUES (1, 1, 901, 700.0, 903), (2, 1, 902, 300.0, NULL), (3, 2, NULL, 2500.0, 903), (4, 3, 901, 650.0, NULL), (5, 4, NULL, 1.0, NULL)) v(id, budget_analytic_id, account_id, budget_amount, x_plan_second);
SELECT oom_enterprise.keep('budget_line');
CREATE TABLE oom_enterprise.e_account_report_budget AS SELECT 1 AS id, 'Year plan' AS name, 1 AS company_id UNION ALL SELECT 2, 'Mixed', 1 UNION ALL SELECT 3, 'Long plan', 1;
SELECT oom_enterprise.keep('account_report_budget');
CREATE TABLE oom_enterprise.e_account_report_budget_item AS SELECT v.id, v.budget_id, a.id AS account_id, v.amount, v.date
FROM (VALUES (1, 1, '400000', 900.0, '2025-01-01'::date), (2, 1, '400000', 950.0, '2025-02-01'), (3, 1, '630000', 400.0, '2025-01-31'),
  (4, 2, '630000', 400.0, '2025-01-31'), (5, 2, '630000', -400.0, '2025-02-28'),
  (6, 3, '400000', -10.0, '2022-01-31'), (7, 3, '400000', -20.0, '2025-12-31')) v(id, budget_id, code, amount, date)
JOIN account_account a ON a.code_store->>'1' = v.code;
SELECT oom_enterprise.keep('account_report_budget_item');
SELECT setval(pg_get_serial_sequence(t, 'id'), 100000) FROM unnest(ARRAY['account_analytic_account']) t;
