-- A small Enterprise Approvals, as strip.sql leaves it. Every name is invented.
-- People: 1 manager of Approvals and the boss of 5, 2 sees all, 3 and 4 approve, 5 asks, 6 left. 9999 is gone.
INSERT INTO res_partner (id, name, email, complete_name, active, type, is_company, commercial_partner_id, autopost_bills)
SELECT 9000 + i, 'Person ' || i, 'person' || i || '@ap.example.com', 'Person ' || i, true, 'contact', i = 9, 9000 + i, 'ask' FROM generate_series(1, 9) i;
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type)
SELECT 9000 + i, 'person' || i, 9000 + i, 1, i <> 6, false, 'email' FROM generate_series(1, 6) i;
INSERT INTO res_company_users_rel (cid, user_id) SELECT 1, 9000 + i FROM generate_series(1, 6) i;
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, 9000 + i FROM ir_model_data d, generate_series(1, 6) i WHERE d.module = 'base' AND d.name = 'group_user';
CREATE TABLE oom_enterprise.e_res_groups_users_rel (uid int, gid int, group_name text);
INSERT INTO oom_enterprise.e_res_groups_users_rel VALUES (9001, 61, 'approvals.group_approval_manager'),
  (9001, 60, 'approvals.group_approval_user'), (9002, 60, 'approvals.group_approval_user'), (9999, 60, 'approvals.group_approval_user');
SELECT oom_enterprise.keep('res_groups_users_rel', 'pairs');
DO $$ DECLARE i int; cal int := (SELECT resource_calendar_id FROM res_company WHERE id = 1); BEGIN
  FOREACH i IN ARRAY ARRAY[1, 5] LOOP
    INSERT INTO resource_resource (id, name, resource_type, user_id, tz, company_id, calendar_id, active, time_efficiency)
    VALUES (9100 + i, 'Person ' || i, 'user', 9000 + i, 'UTC', 1, cal, true, 100);
    INSERT INTO hr_employee (id, name, resource_id, company_id, active, user_id, parent_id) VALUES (9200 + i, 'Person ' || i, 9100 + i, 1, true, 9000 + i, CASE i WHEN 5 THEN 9201 END);
    INSERT INTO hr_version (id, employee_id, name, company_id, active, date_version, last_modified_date, last_modified_uid, hr_responsible_id, resource_calendar_id,
                            marital, distance_home_work_unit, employee_type)
    VALUES (9200 + i, 9200 + i, 'v', 1, true, '2020-01-01', now(), 1, 1, cal, 'single', 'kilometers', 'employee');
    UPDATE hr_employee SET current_version_id = 9200 + i WHERE id = 9200 + i;
  END LOOP;
END $$;
-- Community's own that requests point to.
INSERT INTO ir_sequence (id, name, implementation, padding, number_next, number_increment, prefix, active)
VALUES (9001, 'Purchases', 'no_gap', 4, 13, 1, 'PREQ/', true), (9002, 'More', 'no_gap', 4, 3, 1, 'PREQ/', true);
INSERT INTO product_template (id, name, uom_id, type, service_tracking, categ_id, active, sale_ok, purchase_ok)
SELECT 9001, '{"en_US": "Laptop"}', (SELECT min(id) FROM uom_uom), 'consu', 'no', NULL, true, true, true;
INSERT INTO product_product (id, product_tmpl_id, active) VALUES (9001, 9001, true);
INSERT INTO product_supplierinfo (id, partner_id, product_uom_id, currency_id, product_tmpl_id, delay, min_qty, price)
SELECT 9001, 9009, (SELECT min(id) FROM uom_uom), currency_id, 9001, 1, 0, 900 FROM res_company WHERE id = 1;
INSERT INTO purchase_order (id, name, partner_id, currency_id, company_id, date_order, state)
SELECT 9001, 'P09001', 9009, currency_id, 1, now(), 'purchase' FROM res_company WHERE id = 1;
INSERT INTO purchase_order_line (id, order_id, name, product_id, product_qty, price_unit, product_uom_id)
SELECT 9001, 9001, 'Laptop', 9001, 2, 900, (SELECT min(id) FROM uom_uom);

CREATE TABLE oom_enterprise.e_approval_category (id int, company_id int, sequence int, approval_minimum int, sequence_id int, has_date text, has_period text,
  has_quantity text, has_amount text, has_reference text, has_partner text, has_payment_method text, has_location text, has_product text, requirer_document text,
  approval_type text, manager_approval text, sequence_code text, name jsonb, description jsonb, active bool, approver_sequence bool, automated_sequence bool,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_approval_category (id, company_id, sequence, approval_minimum, sequence_id, has_date, has_payment_method, has_product, has_period, requirer_document,
  approval_type, manager_approval, sequence_code, name, description, active, approver_sequence, automated_sequence, create_uid, create_date) VALUES
 (1, 1, 5, 2, 9001, 'no', 'no', 'required', 'no', 'required', 'purchase', NULL, 'PREQ/', '{"en_US": "Purchases", "nl_NL": "Inkopen"}', '{"en_US": "Laptops"}', true, false, true, 9001, '2024-01-02 08:00'),
 (2, NULL, 6, 1, NULL, 'no', 'no', 'no', 'required', 'optional', NULL, 'required', NULL, '{"en_US": "Trip"}', NULL, true, true, false, 9001, '2024-01-02 08:00'),
 (3, 1, NULL, 1, NULL, 'optional', 'optional', 'no', 'no', 'optional', NULL, NULL, NULL, '{"en_US": "Free"}', NULL, true, false, false, 9999, '2024-01-02 08:00'),
 (4, 1, 8, 3, NULL, 'no', 'no', 'no', 'no', NULL, NULL, NULL, NULL, '{"en_US": "Few"}', NULL, false, false, false, 9001, '2024-01-02 08:00'),
 (5, 1, 9, NULL, 88888, 'maybe', NULL, NULL, NULL, 'optional', NULL, 'approver', 'LOST-', '{"en_US": "Lost numbers"}', NULL, NULL, NULL, true, 9001, '2024-01-02 08:00'),
 (6, 1, 9, 1, 9002, 'no', 'no', 'no', 'no', 'optional', NULL, NULL, 'PREQ/', '{"en_US": "Same prefix"}', NULL, true, false, true, 9001, '2024-01-02 08:00');
SELECT oom_enterprise.keep('approval_category');
CREATE TABLE oom_enterprise.e_approval_category_approver (id int, sequence int, category_id int, user_id int, required bool, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_approval_category_approver VALUES (1, 10, 1, 9004, false), (2, 10, 1, 9003, true), (3, 1, 2, 9003, true), (4, 2, 2, 9004, false),
 (5, 10, 4, 9003, false), (6, 10, 1, 9999, true), (7, 11, 1, 9004, true), (8, 10, 6, 9006, false), (9, 10, 88, 9003, true);
SELECT oom_enterprise.keep('approval_category_approver');

CREATE TABLE oom_enterprise.e_approval_request (id int, category_id int, company_id int, partner_id int, request_owner_id int, name text, location text, reference text,
  request_status text, reason text, date timestamp, date_start timestamp, date_end timestamp, date_confirmed timestamp, quantity float, amount float,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_approval_request (id, category_id, company_id, request_owner_id, name, request_status, date_confirmed, create_uid, create_date, write_date) VALUES
 (101, 1, 1, 9005, 'PREQ/0007', 'pending', '2025-03-01 09:30', 9005, '2025-03-01 09:00', '2025-03-02 10:00'),  -- 3 said yes, 4 still has to
 (102, 1, 1, 9005, 'PREQ/0008', 'approved', '2025-02-01 09:30', 9005, '2025-02-01 09:00', '2025-02-02 10:00'),  -- ordered
 (103, 1, 1, 9005, 'PREQ/0009', 'new', NULL, 9005, '2025-03-03 09:00', '2025-03-03 09:00'),          -- a draft with somebody extra
 (104, 2, NULL, 9005, 'To the fair', 'pending', '2025-03-04 09:30', 9005, '2025-03-04 09:00', '2025-03-04 09:00'),  -- in order, no activity
 (105, 2, 1, 9005, 'Too far', 'refused', '2025-03-04 09:30', 9005, '2025-03-04 09:00', '2025-03-04 09:00'),
 (106, 3, 1, 9005, 'Never mind', 'cancel', NULL, 9005, '2025-03-04 09:00', '2025-03-04 09:00'),
 (107, 3, 1, 9003, 'My own', 'pending', '2025-03-04 09:30', 9003, '2025-03-04 09:00', '2025-03-04 09:00'),        -- waits for its requester
 (108, 77, 1, 9005, 'No type', 'approved', NULL, 9005, '2025-03-04 09:00', '2025-03-04 09:00'),
 (109, 1, 1, 9999, NULL, 'pending', NULL, 9999, '2025-03-04 09:00', '2025-03-04 09:00'),              -- nobody left
 (110, 4, 1, 9005, 'Asked for three', 'pending', '2025-03-04 09:30', 9005, '2025-03-04 09:00', '2025-03-04 09:00'),
 (111, 3, 1, 9005, 'Odd', 'on hold', NULL, 9005, '2025-03-04 09:00', '2025-03-04 09:00'),
 (112, 3, 1, 9005, 'Twice', 'approved', NULL, 9005, '2025-03-04 09:00', '2025-03-04 09:00'),
 (113, 5, 1, 9005, 'LOST-0041', 'approved', NULL, 9005, '2025-03-04 09:00', '2025-03-04 09:00'),
 (114, 3, 1, 9005, 'Draft of mine', 'new', NULL, 9002, '2025-03-04 09:00', '2025-03-04 09:00'),
 (115, 1, 1, 9005, 'PREQ/0010 with a story', 'pending', '2025-03-04 09:30', 9005, '2025-03-04 09:00', '2025-03-04 09:00');  -- both still have to
UPDATE oom_enterprise.e_approval_request SET amount = 1234.565, quantity = 2.5, partner_id = 9009, location = 'Hall 3', reference = 'R-1', reason = '<p>Because</p>',
  date = '2025-03-10 08:00', date_start = '2025-03-11 07:00', date_end = '2025-03-12 16:00' WHERE id = 101;
UPDATE oom_enterprise.e_approval_request SET partner_id = 99999 WHERE id = 102;
INSERT INTO oom_enterprise.e_approval_request (id, category_id, company_id, request_owner_id, name, request_status, date_confirmed, create_uid, create_date, write_date)
SELECT i, 3, 1, 9005, 'Old ' || i, 'approved', '2024-05-01', 9005, '2024-05-01', '2024-05-02' FROM generate_series(1001, 21000) i;
-- 19.0: a request can be archived, and has fields of its own by its type.
ALTER TABLE oom_enterprise.e_approval_category ADD approval_properties_definition jsonb;
UPDATE oom_enterprise.e_approval_category SET approval_properties_definition = CASE id WHEN 3 THEN '[{"name": "aa11", "type": "char", "string": "Cost centre"}]'::jsonb ELSE '[]' END;
ALTER TABLE oom_enterprise.e_approval_request ADD active bool DEFAULT true, ADD approval_properties jsonb;
UPDATE oom_enterprise.e_approval_request SET approval_properties = CASE id WHEN 112 THEN '{"aa11": "C-1"}'::jsonb ELSE '{}' END, active = id <> 105 WHERE id < 1000;
SELECT oom_enterprise.keep('approval_request');

CREATE TABLE oom_enterprise.e_approval_approver (id int, sequence int, user_id int, request_id int, company_id int, status text, required bool, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_approval_approver (id, sequence, user_id, request_id, status, required) VALUES
 (1, 10, 9004, 101, 'pending', false), (2, 10, 9003, 101, 'approved', true), (3, 10, 9003, 102, 'approved', true), (4, 10, 9004, 102, 'approved', false),
 (5, 10, 9003, 103, 'new', true), (6, 10, 9004, 103, 'new', false), (7, 10, 9002, 103, 'new', false),
 (8, 2, 9004, 104, 'waiting', false), (9, 1, 9003, 104, 'pending', true), (10, 1, 9003, 105, 'refused', true), (11, 2, 9004, 105, 'waiting', false),
 (12, 10, 9003, 106, 'cancel', false), (13, 10, 9003, 107, 'pending', false), (14, 10, 9003, 108, 'approved', false), (15, 10, 9999, 109, 'pending', true),
 (16, 10, 9003, 110, 'pending', false), (17, 10, 9003, 111, 'thinking', false), (18, 10, 9003, 112, 'pending', false), (19, 11, 9003, 112, 'approved', true),
 (20, 10, 9003, 113, 'approved', false), (21, 10, 9004, 114, 'new', false), (22, NULL, 9004, 115, 'pending', false), (23, 10, 9003, 115, 'pending', true);
INSERT INTO oom_enterprise.e_approval_approver (id, sequence, user_id, request_id, status, required)
SELECT i * 2 + u, 10, 9003 + u, i, 'approved', false FROM generate_series(1001, 21000) i, generate_series(0, 1) u;
SELECT oom_enterprise.keep('approval_approver');

CREATE TABLE oom_enterprise.e_approval_product_line (id int, approval_request_id int, company_id int, product_id int, product_uom_id int, description text, quantity float,
  purchase_order_line_id int, seller_id int, warehouse_id int, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_approval_product_line (id, approval_request_id, product_id, product_uom_id, description, quantity, purchase_order_line_id, seller_id, warehouse_id) VALUES
 (1, 102, 9001, (SELECT min(id) FROM uom_uom), 'A fast one', 2, 9001, 9001, 1), (2, 101, 9001, NULL, NULL, 0.125, NULL, 88888, NULL),
 (3, 101, 99999, 99999, 'Gone thing', 3, 99999, NULL, NULL), (4, 108, 9001, NULL, 'x', 1, NULL, NULL, NULL), (5, 101, NULL, NULL, 'Something green', 1, NULL, NULL, NULL), (6, 103, 9001, NULL, 'Mine', 1, NULL, NULL, NULL);
SELECT oom_enterprise.keep('approval_product_line');

-- History, followers, files and activities, parked by strip.sql.
INSERT INTO mail_message (id, model, res_id, message_type, author_id, body, date, email_from, create_uid, create_date) VALUES
 (90001, 'oom:approval.request', 101, 'comment', 9005, '<p>Please</p>', '2025-03-01 09:31', 'person5@ap.example.com', 9005, '2025-03-01 09:31'),
 (90002, 'oom:approval.request', 101, 'notification', 9003, '<p>Approved</p>', '2025-03-02 10:00', 'person3@ap.example.com', 9003, '2025-03-02 10:00'),
 (90003, 'oom:approval.request', 108, 'comment', 9005, '<p>Stays parked</p>', '2025-03-02 10:00', 'person5@ap.example.com', 9005, '2025-03-02 10:00');
INSERT INTO mail_followers (res_model, res_id, partner_id) VALUES ('oom:approval.request', 101, 9005), ('oom:approval.request', 101, 9004);
INSERT INTO ir_attachment (id, name, res_model, res_id, res_field, type, db_datas, company_id) VALUES
 (90001, 'quote.txt', 'oom:approval.request', 101, NULL, 'binary', 'a quote', 1), (90002, 'image', 'oom:approval.category', 1, 'image', 'binary', 'x', NULL),
 (90003, 'draft.txt', 'oom:approval.request', 103, NULL, 'binary', 'later', 1);
-- Enterprise's own type of activity: a message is of it, so strip_records.py kept it, archived.
INSERT INTO mail_activity_type (id, name, delay_count, delay_unit, delay_from, chaining_type, category, active)
VALUES (77777, '{"en_US": "Approval"}', 0, 'days', 'previous_activity', 'suggest', 'default', false);
INSERT INTO oom_enterprise.activity_types VALUES (77777);
CREATE TABLE oom_enterprise.e_mail_activity AS SELECT * FROM mail_activity WHERE false;
INSERT INTO oom_enterprise.e_mail_activity (id, res_model, res_id, activity_type_id, user_id, date_deadline, summary, active, automated) VALUES
 (90001, 'approval.request', 101, 77777, 9004, '2025-03-01', NULL, true, false), (90003, 'approval.request', 115, 77777, 9004, '2025-03-04', NULL, true, false),
 (90004, 'approval.request', 115, 77777, 9003, '2025-03-04', NULL, true, false), (90005, 'approval.request', 105, 77777, 9004, '2025-03-04', NULL, true, false);
INSERT INTO oom_enterprise.e_mail_activity (id, res_model, res_id, activity_type_id, user_id, date_deadline, summary, active)
SELECT 90002, 'approval.request', 101, res_id, 9004, '2025-03-05', 'Call first', true FROM ir_model_data WHERE module = 'mail' AND name = 'mail_activity_data_todo';
SELECT oom_enterprise.keep('mail_activity', 'rows');
