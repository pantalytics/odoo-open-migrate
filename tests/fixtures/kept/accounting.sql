-- Invented demo rows. Every date hangs on today, so the check holds on any day.
CREATE FUNCTION pg_temp.m(n int) RETURNS date LANGUAGE sql AS  -- the last day of the month n months from now
  $$ SELECT (date_trunc('month', CURRENT_DATE) + (n + 1) * interval '1 month' - interval '1 day')::date $$;

INSERT INTO account_account (id, name, account_type, code_store, active, reconcile)
SELECT i, jsonb_build_object('en_US', n), t, jsonb_build_object('1', c), true, false FROM (VALUES
  (901, 'Machines', 'asset_fixed', '020000'), (902, 'Machines, depreciation', 'asset_fixed', '020900'),
  (903, 'Depreciation of machines', 'expense_depreciation', '480000'), (904, 'Vans', 'asset_fixed', '021000'),
  (905, 'Loss on sales', 'expense', '490000')) v(i, n, t, c);
INSERT INTO account_account_res_company_rel (account_account_id, res_company_id)
SELECT i, 1 FROM generate_series(901, 905) i;

CREATE TEMP TABLE e (id int, asset int, day date, state text, debit int, credit int, amount numeric, kind text, given bool);
INSERT INTO e
-- 902 Lathe: five posted months, 55 to come. One entry has no depreciation value of its own.
SELECT 9000 + i, 902, pg_temp.m(i - 6), CASE WHEN i < 6 THEN 'posted' ELSE 'draft' END, 903, 902, 90, 'depreciation', i <> 3
FROM generate_series(1, 60) i;
INSERT INTO e VALUES
 (9101, 903, pg_temp.m(-4), 'posted', 903, 902, 500, 'depreciation', true),
 (9102, 903, pg_temp.m(-3), 'posted', 903, 902, 500, 'depreciation', true),
 (9103, 903, pg_temp.m(-2) - 3, 'posted', 905, 904, 2000, 'sale', true),
 (9111, 904, pg_temp.m(-3), 'posted', 903, 902, 1000, 'depreciation', true),
 (9112, 904, pg_temp.m(9), 'draft', 903, 902, 1000, 'depreciation', true),
 (9113, 904, pg_temp.m(21), 'draft', 903, 902, 1000, 'depreciation', true),
 (9121, 905, pg_temp.m(-2), 'posted', 903, 902, 100, 'depreciation', true),
 (9122, 905, pg_temp.m(3), 'draft', 903, 902, 100, 'depreciation', true),
 (9131, 906, pg_temp.m(-5), 'posted', 903, 902, 250, 'depreciation', true),
 (9132, 906, pg_temp.m(-4), 'posted', 903, 902, 250, 'depreciation', true),
 (9141, 909, pg_temp.m(-3), 'posted', 903, 902, 100, 'depreciation', true),
 (9142, 909, pg_temp.m(-3), 'posted', 905, 902, 200, 'negative_revaluation', true),
 (9143, 909, pg_temp.m(-3), 'cancel', 903, 902, 77, 'depreciation', true),
 (9151, 910, pg_temp.m(-1), 'draft', 903, 902, 60, 'depreciation', true),
 (9152, 910, pg_temp.m(0), 'draft', 903, 902, 60, 'depreciation', true),
 (9191, NULL, pg_temp.m(-6), 'posted', 901, 15, 6000, NULL, false);

INSERT INTO account_move (id, name, journal_id, company_id, currency_id, state, move_type, auto_post, date, sequence_prefix, sequence_number)
SELECT e.id, CASE WHEN e.state = 'draft' THEN NULL ELSE 'DEP/' || e.id END, j.id, 1, c.currency_id, e.state, 'entry',
  CASE WHEN e.state = 'draft' THEN 'at_date' ELSE 'no' END, e.day, 'DEP/', e.id
FROM e, res_company c, account_journal j WHERE c.id = 1 AND j.code = 'MISC';
INSERT INTO account_move_line (move_id, company_id, journal_id, currency_id, company_currency_id, display_type, parent_state, date, move_name,
  account_id, name, debit, credit, balance, amount_currency, id)
SELECT e.id, 1, m.journal_id, m.currency_id, m.currency_id, 'product', e.state, e.day, m.name, s.account, 'Depreciation',
  greatest(s.sign, 0) * e.amount, greatest(-s.sign, 0) * e.amount, s.sign * e.amount, s.sign * e.amount, e.id * 10 + (s.sign + 1) / 2
FROM e JOIN account_move m ON m.id = e.id CROSS JOIN LATERAL (VALUES (e.debit, 1), (e.credit, -1)) s(account, sign);

-- last month is closed: the grinder's entry of that month still waits
UPDATE res_company SET fiscalyear_lock_date = pg_temp.m(-1) WHERE id = 1;

CREATE TABLE oom_enterprise.test_totals AS
  SELECT account_id, sum(balance) AS balance, count(*) AS items FROM account_move_line WHERE parent_state = 'posted' GROUP BY account_id;

CREATE TABLE oom_enterprise.e_account_move AS SELECT id, asset AS asset_id, kind AS asset_move_type,
  CASE WHEN given THEN amount END AS depreciation_value, 30 AS asset_number_days, day AS asset_depreciation_beginning_date FROM e WHERE asset IS NOT NULL;
SELECT oom_enterprise.keep('account_move', 'columns');

CREATE TABLE oom_enterprise.e_account_asset (id int, name text, state text, active bool, company_id int, currency_id int, model_id int,
  parent_id int, account_asset_id int, account_depreciation_id int, account_depreciation_expense_id int, journal_id int,
  original_value numeric, salvage_value numeric, salvage_value_pct float, book_value numeric, already_depreciated_amount_import numeric,
  acquisition_date date, disposal_date date, prorata_date date, prorata_computation_type text, method text, method_number int,
  method_period text, method_progress_factor float, asset_group_id int, analytic_distribution jsonb,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_account_asset
SELECT v.id, v.name, v.state, v.active, 1, 1, v.model, v.parent, v.acc, 902, 903, (SELECT id FROM account_journal WHERE code = 'MISC'), v.value,
  v.salvage, v.pct, v.book, v.imported, v.start, v.gone, v.start, v.prorata, v.method, v.number, v.period, 0.3, v.grp,
  CASE WHEN v.id = 902 THEN '{"1": 100}'::jsonb END, 2, '2024-03-01 09:00', 2, '2024-03-02 09:00'
FROM (VALUES
 (901, 'Machines, 5 years', 'model', true, NULL::int, NULL::int, 901, 0, 0, 0.1, 0, 0, NULL::date, NULL::date, 'constant_periods', 'linear', 5, '12', NULL::int),
 (902, 'Lathe', 'open', true, 901, NULL, 901, 6000, 600, NULL, 6150, 0, date_trunc('month', pg_temp.m(-6))::date, NULL, 'constant_periods', 'linear', 60, '1', 1),
 (903, 'Blue van', 'close', true, NULL, NULL, 904, 3000, 0, NULL, 0, 0, date_trunc('month', pg_temp.m(-4))::date, pg_temp.m(-2) - 3, 'none', 'linear', 6, '1', NULL),
 (904, 'Press', 'open', true, 901, NULL, 901, 4000, 0, NULL, 2000, 1000, date_trunc('month', pg_temp.m(-14))::date, NULL, 'none', 'linear', 4, '12', NULL),
 (905, 'Drill', 'paused', true, 901, NULL, 901, 1000, 0, NULL, 900, 0, date_trunc('month', pg_temp.m(-2))::date, NULL, 'none', 'linear', 10, '1', NULL),
 (906, 'Saw', 'close', false, 901, NULL, 901, 500, 0, NULL, 0, 0, date_trunc('month', pg_temp.m(-5))::date, NULL, 'none', 'linear', 2, '1', NULL),
 (907, 'Lathe, new motor', 'open', true, 901, 902, 901, 600, 0, NULL, 600, 0, date_trunc('month', pg_temp.m(0))::date, NULL, 'none', 'degressive_then_linear', 18, '1', 1),
 (908, 'Bench', 'draft', true, NULL, NULL, NULL, 800, 0, NULL, 800, 0, pg_temp.m(0), NULL, 'daily_computation', 'degressive', 3, '12', NULL),
 (909, 'Welder', 'open', true, NULL, NULL, 904, 1000, 0, NULL, 700, 0, date_trunc('month', pg_temp.m(-3))::date, NULL, 'none', 'linear', 10, '1', NULL),
 (910, 'Grinder', 'open', true, NULL, NULL, 904, 120, 0, NULL, 120, 0, date_trunc('month', pg_temp.m(-1))::date, NULL, 'none', 'linear', 2, '1', NULL),
 (911, 'Nothing known', 'draft', true, NULL, NULL, NULL, 10, 0, NULL, 10, 0, NULL, NULL, 'none', 'linear', 2, '1', NULL)
) v(id, name, state, active, model, parent, acc, value, salvage, pct, book, imported, start, gone, prorata, method, number, period, grp);
UPDATE oom_enterprise.e_account_asset SET account_depreciation_id = NULL, account_depreciation_expense_id = NULL WHERE id = 911;
SELECT oom_enterprise.keep('account_asset');
CREATE TABLE oom_enterprise.e_account_asset_group AS SELECT 1 AS id, 'Workshop' AS name, 1 AS company_id;
SELECT oom_enterprise.keep('account_asset_group');
CREATE TABLE oom_enterprise.e_asset_move_line_rel AS SELECT 902 AS asset_id, 91911 AS line_id;
SELECT oom_enterprise.keep('asset_move_line_rel');
CREATE TABLE oom_enterprise.e_account_account AS SELECT 901 AS id, 'validate' AS create_asset, true AS multiple_assets_per_line
  UNION ALL SELECT 904, 'no', false;
SELECT oom_enterprise.keep('account_account', 'columns');
CREATE TABLE oom_enterprise.e_account_account_account_asset_rel AS SELECT 901 AS account_account_id, 901 AS account_asset_id
  UNION ALL SELECT 904, 901;
SELECT oom_enterprise.keep('account_account_account_asset_rel');

INSERT INTO mail_message (id, model, res_id, message_type, body, date) VALUES
  (9001, 'oom:account.asset', 902, 'comment', '<p>Serviced in spring</p>', '2024-05-01 10:00');
CREATE TABLE oom_enterprise.e_account_fiscal_year AS SELECT 1 AS id, 'Long first year' AS name, '2023-10-01'::date AS date_from,
  '2024-12-31'::date AS date_to, 1 AS company_id, 2 AS create_uid, '2023-10-02'::timestamp AS create_date;
SELECT oom_enterprise.keep('account_fiscal_year');
CREATE TABLE oom_enterprise.e_account_loan AS SELECT 1 AS id, 'Building' AS name;
SELECT oom_enterprise.keep('account_loan');

-- new records come after the hand-numbered ones
SELECT setval(pg_get_serial_sequence(t, 'id'), 100000) FROM unnest(ARRAY['account_account', 'account_move', 'account_move_line', 'mail_message']) t;
