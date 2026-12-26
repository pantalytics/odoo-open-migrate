-- What a load cannot place: a clock per website, an unknown unit, and rented goods on a shelf. Every name is invented.
-- try_load.py rental_stock --then rental_website --fixture rental_website --install pan_rental_stock,pan_website_rental
INSERT INTO res_partner (id, name, complete_name, active, type, is_company, commercial_partner_id, autopost_bills)
SELECT i, 'Branch ' || i, 'Branch ' || i, true, 'contact', true, i, 'ask' FROM generate_series(9001, 9003) i;
CREATE TEMP TABLE branch AS SELECT * FROM res_company WHERE id = 1;
INSERT INTO res_company SELECT (jsonb_populate_record(b, jsonb_build_object('id', i, 'name', 'Branch ' || i, 'partner_id', i, 'parent_path', i || '/'))).*
  FROM branch b, generate_series(9001, 9003) i;
INSERT INTO stock_location (id, name, complete_name, usage, company_id, parent_path, active) VALUES (9050, 'Theirs', 'Theirs', 'internal', 9002, '9050/', true);
CREATE TEMP TABLE site AS SELECT * FROM website ORDER BY id LIMIT 1;
INSERT INTO website SELECT (jsonb_populate_record(s, jsonb_build_object('id', i, 'name', 'Shop ' || i, 'domain', NULL, 'company_id', CASE i WHEN 9803 THEN 9002 ELSE 9001 END))).*
  FROM site s, generate_series(9801, 9803) i;
CREATE TABLE oom_enterprise.e_res_company (id int, rental_loc_id int, renting_forbidden_mon bool, renting_minimal_time_duration int, renting_minimal_time_unit text);
INSERT INTO oom_enterprise.e_res_company SELECT 1, lot_stock_id, true, -3, 'day' FROM stock_warehouse WHERE company_id = 1  -- on the shelf; below zero
 UNION ALL VALUES (9001, 9050, NULL, 3, 'moon'), (9002, 77777, true, 1, 'month'), (9003, NULL, NULL, 0, 'hour'), (99999, 9050, true, 1, 'day');  -- another's; gone
SELECT oom_enterprise.keep('res_company', 'columns');
CREATE TABLE oom_enterprise.e_website (id int, tz text);
INSERT INTO oom_enterprise.e_website VALUES (9801, 'Europe/Brussels'), (9802, 'Asia/Tokyo'), (9803, 'Asia/Tokyo');
SELECT oom_enterprise.keep('website', 'columns');
CREATE TABLE oom_enterprise.e_sale_order_line (id int, is_rental bool);
SELECT oom_enterprise.keep('sale_order_line', 'columns');
CREATE TABLE before_clock AS SELECT id, pan_rental_tz FROM res_company;
