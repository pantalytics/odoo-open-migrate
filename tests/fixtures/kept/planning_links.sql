-- Shifts for projects and sales orders, as strip.sql leaves them. Every name is invented.
INSERT INTO res_partner (id, name, complete_name, active, type, is_company, commercial_partner_id, autopost_bills)
VALUES (9001, 'Branch', 'Branch', true, 'contact', true, 9001, 'ask'), (9002, 'Customer', 'Customer', true, 'contact', true, 9002, 'ask');
CREATE TEMP TABLE branch AS SELECT * FROM res_company WHERE id = 1;
UPDATE branch SET id = 9002, name = 'Branch', partner_id = 9001, parent_path = '9002/';
INSERT INTO res_company SELECT * FROM branch;
INSERT INTO mail_alias (id, alias_model_id, alias_defaults, alias_contact)
SELECT i, m.id, '{}', 'everyone' FROM ir_model m, generate_series(9201, 9203) i WHERE m.model = 'project.task';
INSERT INTO project_project (id, name, alias_id, active, company_id, privacy_visibility, last_update_status, allow_timesheets)
VALUES (9201, '{"en_US": "New roof"}', 9201, true, 1, 'employees', 'to_define', true),
       (9202, '{"en_US": "Office work"}', 9202, true, NULL, 'employees', 'to_define', true),
       (9203, '{"en_US": "Of the branch"}', 9203, true, 9002, 'employees', 'to_define', true);
INSERT INTO project_task (id, name, project_id, company_id, active, state, priority)
VALUES (9401, 'Tiles', 9201, 1, true, '01_in_progress', '0'), (9402, 'Gutter', 9201, 1, true, '01_in_progress', '0'),
       (9403, 'Letters', 9202, NULL, true, '01_in_progress', '0');
INSERT INTO product_template (id, uom_id, type, service_tracking, name, active, sale_ok, invoice_policy, list_price)
SELECT 9501, (SELECT res_id FROM ir_model_data WHERE module = 'uom' AND name = 'product_uom_hour'), 'service', 'no', '{"en_US": "Roofing"}', true, true, 'order', 50;
INSERT INTO product_product (id, product_tmpl_id, active) VALUES (9501, 9501, true);
INSERT INTO sale_order (id, name, state, company_id, partner_id, partner_invoice_id, partner_shipping_id, date_order, currency_id)
SELECT 9600 + i, 'S960' || i, 'sale', c, 9002, 9002, 9002, now(), (SELECT currency_id FROM res_company WHERE id = 1)
  FROM (VALUES (1, 1), (2, 9002)) v(i, c);
INSERT INTO sale_order_line (id, order_id, company_id, currency_id, state, product_id, product_uom_id, name, product_uom_qty, price_unit, customer_lead)
SELECT id + 100, id, company_id, currency_id, 'sale', 9501, uom_id, 'Roofing', 40, 50, 0
  FROM sale_order, (SELECT uom_id FROM product_template WHERE id = 9501) p WHERE id IN (9601, 9602);
INSERT INTO resource_resource (id, name, resource_type, tz, company_id, active, time_efficiency)
VALUES (9101, 'Lift', 'material', 'Europe/Amsterdam', 1, true, 100);

-- What a service, a role and a company said of planning.
INSERT INTO product_template (id, uom_id, type, service_tracking, name, active, sale_ok, invoice_policy, list_price)
SELECT 9501 + i, uom_id, 'service', 'no', '{"en_US": "Other"}', i <> 2, true, 'order', 50 FROM product_template, generate_series(1, 2) i WHERE id = 9501;
CREATE TABLE oom_enterprise.e_planning_role (id int, name jsonb, active bool, sync_shift_rental bool);
INSERT INTO oom_enterprise.e_planning_role VALUES (31, '{"en_US": "Roofer"}', true, true), (32, '{"en_US": "Painter"}', true, false);
SELECT oom_enterprise.keep('planning_role');
INSERT INTO oom_enterprise.fields VALUES ('product.template', 'planning_role_id', 'many2one', 'planning.role', 'Planning Role', 'base');
CREATE TABLE oom_enterprise.e_product_template (id int, planning_enabled bool, planning_role_id int);
INSERT INTO oom_enterprise.e_product_template VALUES (9501, true, 31), (9502, false, 32), (9503, true, NULL), (77777, true, 31);
SELECT oom_enterprise.keep('product_template', 'columns');
CREATE TABLE oom_enterprise.e_res_company (id int, planning_generation_interval int, planning_employee_unavailabilities text, planning_self_unassign_days_before int);
INSERT INTO oom_enterprise.e_res_company VALUES (1, 9, 'switch', 5), (9002, 36, 'unassign', 3);
SELECT oom_enterprise.keep('res_company', 'columns');
CREATE TABLE oom_enterprise.e_planning_recurrency (id int, repeat_interval int, repeat_number int, company_id int, repeat_unit text,
  repeat_type text, repeat_until timestamp, last_generated_end_datetime timestamp);
INSERT INTO oom_enterprise.e_planning_recurrency VALUES (1, 1, NULL, 1, 'week', 'forever', NULL, NULL);
SELECT oom_enterprise.keep('planning_recurrency');
-- second_project is a field of the customer's own on the same model.
INSERT INTO oom_enterprise.fields VALUES
 ('planning.slot', 'project_id', 'many2one', 'project.project', 'Project', 'base'),
 ('planning.slot', 'x_second_project', 'many2one', 'project.project', 'Second Project', 'manual'),
 ('planning.slot', 'task_id', 'many2one', 'project.task', 'Task', 'base'),
 ('planning.slot', 'sale_line_id', 'many2one', 'sale.order.line', 'Line', 'base'),
 ('planning.slot', 'sale_order_id', 'many2one', 'sale.order', 'Order', 'base');
CREATE TABLE oom_enterprise.e_planning_slot (id int, resource_id int, company_id int, recurrency_id int, state text, name text,
  publication_warning bool, start_datetime timestamp, end_datetime timestamp, allocated_hours float, allocated_percentage float,
  project_id int, x_second_project int, task_id int, sale_line_id int, sale_order_id int);
INSERT INTO oom_enterprise.e_planning_slot
SELECT id, 9101, 1, CASE WHEN id >= 10 THEN 1 END, 'published', 'Shift ' || CASE WHEN id < 10 THEN id::text ELSE 'on the roof' END, id = 2,
       day + (CASE WHEN id < 10 THEN id ELSE (id - 9) * 7 END) * interval '1 day', day + (CASE WHEN id < 10 THEN id ELSE (id - 9) * 7 END) * interval '1 day' + interval '8 hours',
       8, 100, project, CASE WHEN id = 1 THEN 9202 END, task, line, sale
  FROM (SELECT date_trunc('day', now() AT TIME ZONE 'utc') + interval '10 hours' AS day) d, (VALUES
  (1, 9201, 9401, 9701, 9601),
  (2, 9202, 9403, NULL, NULL),    -- changed after it was sent
  (3, NULL, 9402, NULL, NULL),    -- the task says which project
  (4, 9201, 9403, NULL, NULL),    -- a task of another project
  (5, 9203, NULL, 9702, 9602),    -- of another company
  (6, 77777, NULL, 88888, NULL),  -- gone
  (7, NULL, NULL, NULL, 9601),    -- an order without a line
  (8, NULL, NULL, NULL, NULL),
  (10, 9201, 9401, 9701, 9601), (11, 9201, 9401, 9701, 9601), (12, 9201, 9402, 9701, 9601), (13, 9201, 9401, 9701, 9601)
  ) v(id, project, task, line, sale);
SELECT oom_enterprise.keep('planning_slot');

-- When the tasks were planned to start; one after its deadline.
UPDATE project_task SET date_deadline = '2031-03-05 16:00:00' WHERE id IN (9401, 9402);
CREATE TABLE oom_enterprise.e_project_task (id int, planned_date_begin timestamp);
INSERT INTO oom_enterprise.e_project_task VALUES (9401, '2031-03-03 08:00:00'), (9402, '2031-03-09 08:00:00'), (9403, NULL);
SELECT oom_enterprise.keep('project_task', 'columns');

-- A shift template for a project.
CREATE TABLE oom_enterprise.e_planning_slot_template (id int, sequence int, duration_days int, active bool, start_time float, end_time float, project_id int);
INSERT INTO oom_enterprise.e_planning_slot_template VALUES (1, 1, 1, true, 8, 17, 9201), (2, 2, 1, true, 9, 12, 77777);
SELECT oom_enterprise.keep('planning_slot_template');
INSERT INTO oom_enterprise.fields VALUES ('planning.slot.template', 'project_id', 'many2one', 'project.project', 'Project', 'base');
