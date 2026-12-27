-- Invented demo rows, as they are called up to 18.0: the percentage is on the category, and one per
-- vehicle. The names of the tables and columns are not verified against a real backup.
SET search_path = oom_enterprise, public;
SELECT account(900 + i, 'Cost ' || i, 'expense') FROM generate_series(1, 6) i;
CREATE TABLE e_account_disallowed_expenses_category (id int, company_id int, code text, name jsonb, active bool, car_category bool,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
CREATE TABLE e_account_disallowed_expenses_rate (id int, category_id int, company_id int, date_from date, rate float);
CREATE TABLE e_fleet_disallowed_expenses_rate (id int, vehicle_id int, company_id int, date_from date, rate float);
CREATE TABLE e_account_account (id int, disallowed_expenses_category_id int);
SELECT keep('account_disallowed_expenses_category'), keep('account_disallowed_expenses_rate'), keep('fleet_disallowed_expenses_rate'),
  keep('account_account', 'columns');
INSERT INTO fields (model, name, ttype, relation) VALUES
 ('account.account', 'disallowed_expenses_category_id', 'many2one', 'account.disallowed.expenses.category'),
 ('account.disallowed.expenses.rate', 'category_id', 'many2one', 'account.disallowed.expenses.category'),
 ('fleet.disallowed.expenses.rate', 'vehicle_id', 'many2one', 'fleet.vehicle');
INSERT INTO e_account_disallowed_expenses_category VALUES
 (1, NULL, '1201', '{"en_US": "Meals"}', true, false, 2, '2024-03-01', 2, '2024-03-01'),
 (2, 1, '1202', '{"en_US": "Cars"}', true, true, 2, '2024-03-01', 2, '2024-03-01');
INSERT INTO e_account_account VALUES (901, 1), (902, 1), (903, 2);
INSERT INTO e_account_disallowed_expenses_rate VALUES (1, 1, 1, '2020-01-01', 31), (2, 1, 1, '2025-07-01', 26.5), (3, 2, NULL, '2020-01-01', 25);
INSERT INTO e_fleet_disallowed_expenses_rate VALUES (1, 7, 1, '2020-01-01', 40);
