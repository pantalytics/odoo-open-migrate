-- Invented demo rows, as 19.0 has them: the percentage is on the account. Two companies share one.
SET search_path = oom_enterprise, public;
SELECT account(900 + i, 'Cost ' || i, 'expense') FROM generate_series(1, 6) i;
CREATE TABLE e_account_fiscal_category (id int, company_id int, code text, name jsonb, active bool, car_category bool,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
CREATE TABLE e_account_account_fiscal_rate (id int, related_account_id int, company_id int, date_from date, rate float);
CREATE TABLE e_account_account (id int, fiscal_category_id int);
SELECT keep('account_fiscal_category'), keep('account_account_fiscal_rate'), keep('account_account', 'columns');
INSERT INTO fields (model, name, ttype, relation) VALUES
 ('account.account', 'fiscal_category_id', 'many2one', 'account.fiscal.category'),
 ('account.account.fiscal.rate', 'related_account_id', 'many2one', 'account.account');
INSERT INTO e_account_fiscal_category SELECT id, 1, code, name::jsonb, active, car, 2, '2024-03-01 09:00', 2, '2024-03-02 09:00' FROM (VALUES
 -- 1 has two accounts with the same percentages, 2 two with others, 3 is archived, 4 has nothing
 (1, '1201', '{"en_US": "Meals", "nl_NL": "Eten"}', true, false), (2, '1202', '{"en_US": "Cars"}', true, true),
 (3, NULL, '{"en_US": "Fines"}', false, false), (4, '1204', '{"en_US": "Empty"}', true, false)) v(id, code, name, active, car);
INSERT INTO e_account_account VALUES (901, 1), (902, 1), (903, 2), (904, 2), (905, 3), (906, NULL);
INSERT INTO e_account_account_fiscal_rate VALUES
 (1, 901, 1, '2020-01-01', 31), (2, 901, 1, '2025-07-01', 26.5), (3, 902, 1, '2020-01-01', 31), (4, 902, 1, '2025-07-01', 26.5),
 (5, 903, 1, '2020-01-01', 25), (6, 904, 1, '2020-01-01', 50), (7, 905, 1, '2020-01-01', 100),
 (8, 906, 1, '2020-01-01', 10), (9, 905, 1, '2024-01-01', 130);
SELECT entry(50000 + a, d::date, 'posted', jsonb_build_array(jsonb_build_array(900 + a % 10, 200), jsonb_build_array(906, -200)))
  FROM generate_series(1, 5) x, LATERAL (VALUES (x, '2025-06-30'), (x + 10, '2025-07-01')) v(a, d);
SELECT books();
