-- Worksheets of a small field service, as strip.sql leaves them. Every name is invented.
-- Run it after field_service, which makes the work orders:
--   try_load.py field_service --fixture worksheets --then worksheets
ALTER TABLE res_partner ALTER autopost_bills SET DEFAULT 'ask';
INSERT INTO ir_config_parameter (key, value) VALUES ('ir_attachment.location', 'db');
INSERT INTO res_partner (id, name, complete_name, active, type, is_company, commercial_partner_id)
VALUES (9110, 'Lakeside Hotel', 'Lakeside Hotel', true, 'contact', true, 9110),
       (9102, 'Sam Fitter', 'Sam Fitter', true, 'contact', false, 9102);
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type)
VALUES (9102, 'sam', 9102, 1, true, false, 'email');
INSERT INTO res_company_users_rel (cid, user_id) VALUES (1, 9102);
INSERT INTO res_groups_users_rel (gid, uid) SELECT res_id, 9102 FROM ir_model_data WHERE module = 'base' AND name = 'group_user';
CREATE TABLE oom_enterprise.e_res_groups_users_rel (uid int, gid int, group_name text);
INSERT INTO oom_enterprise.e_res_groups_users_rel VALUES (9102, 70, 'industry_fsm.group_fsm_user');
SELECT oom_enterprise.keep('res_groups_users_rel', 'pairs');
INSERT INTO mail_alias (id, alias_model_id, alias_defaults, alias_contact)
SELECT i, m.id, '{}', 'everyone' FROM ir_model m, generate_series(9201, 9202) i WHERE m.model = 'project.task';
INSERT INTO project_project (id, name, alias_id, active, company_id, privacy_visibility, last_update_status, allow_timesheets)
VALUES (9201, '{"en_US": "On-site visits"}', 9201, true, 1, 'followers', 'to_define', false),
       (9202, '{"en_US": "Office work"}', 9202, true, 1, 'followers', 'to_define', false);
INSERT INTO project_tags (id, name, color) VALUES (9301, '{"en_US": "Heating"}', 3), (9302, '{"en_US": "Cellar"}', 4);
-- 9401 done and filled in, 9402 open and half filled in, 9403 open and not opened yet,
-- 9404 done and never filled in, 9405 no field service job.
INSERT INTO project_task (id, name, project_id, partner_id, company_id, active, state, priority, color, date_end, create_uid, create_date, write_date)
VALUES (9401, 'Yearly service', 9201, 9110, 1, true, '1_done', '0', 0, '2024-04-01 10:45:00', 2, '2024-03-01 08:00:00', '2024-04-01 10:45:00'),
       (9402, 'Boiler makes noise', 9201, 9110, 1, true, '01_in_progress', '0', 0, NULL, 2, '2024-05-02 08:00:00', '2024-05-02 08:00:00'),
       (9403, 'Next year', 9201, 9110, 1, true, '01_in_progress', '0', 0, NULL, 2, '2024-06-02 08:00:00', '2024-06-02 08:00:00'),
       (9404, 'Forgotten sheet', 9201, 9110, 1, true, '1_done', '0', 0, '2024-02-01 08:00:00', 2, '2024-02-01 08:00:00', '2024-02-01 08:00:00'),
       (9405, 'Newsletter', 9202, NULL, 1, true, '01_in_progress', '0', 0, NULL, 2, '2024-06-01 08:00:00', '2024-06-01 08:00:00');
INSERT INTO project_task_user_rel (task_id, user_id) VALUES (9402, 9102), (9403, 9102);
CREATE TABLE oom_enterprise.e_project_project (id int, is_fsm bool, allow_worksheets bool, worksheet_template_id int);
INSERT INTO oom_enterprise.e_project_project VALUES (9201, true, true, 2), (9202, false, false, NULL);
SELECT oom_enterprise.keep('project_project', 'columns');
CREATE TABLE oom_enterprise.e_project_task (id int, planned_date_begin timestamp, fsm_done bool, worksheet_template_id int, worksheet_signed_by text);
INSERT INTO oom_enterprise.e_project_task VALUES (9401, '2024-04-01 09:00:00', true, 2, 'Pat Porter'), (9402, NULL, false, 2, NULL),
  (9403, NULL, false, 2, NULL), (9404, '2024-02-01 07:00:00', true, 2, NULL), (9405, NULL, false, 2, NULL);
SELECT oom_enterprise.keep('project_task', 'columns');

CREATE TABLE oom_enterprise.e_worksheet_template (id int, name jsonb, active bool, sequence int, company_id int, model_id int,
  res_model text, color int, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_worksheet_template VALUES
  (2, '{"en_US": "Boiler sheet"}', true, 3, 1, 90001, 'project.task', 0, 2, '2023-01-01 08:00:00', 2, '2023-01-02 08:00:00'),
  (3, '{"en_US": "Old sheet"}', false, 9, NULL, 90003, 'project.task', 0, 2, '2020-01-01 08:00:00', 2, '2020-01-02 08:00:00'),
  (5, '{"en_US": "Paint check"}', true, 1, NULL, 90005, 'quality.check', 0, 2, '2023-01-01 08:00:00', 2, '2023-01-02 08:00:00');
SELECT oom_enterprise.keep('worksheet_template');
UPDATE oom_enterprise.tables SET model = 'worksheet.template' WHERE name = 'worksheet_template';
INSERT INTO oom_enterprise.designs VALUES (2, 'x_sheet_2'), (3, 'x_sheet_3'), (5, 'x_sheet_5');
INSERT INTO oom_enterprise.asked VALUES
  (1, 'x_sheet_2', 'x_name', 'char', NULL, NULL, '{"en_US": "Name"}', NULL, false, true, NULL),
  (2, 'x_sheet_2', 'x_project_task_id', 'many2one', 'project.task', NULL, '{"en_US": "Task"}', NULL, true, true, NULL),
  (3, 'x_sheet_2', 'x_ok', 'boolean', NULL, NULL, '{"en_US": "Valve closed"}', '{"en_US": "Turn it right"}', false, true, NULL),
  (4, 'x_sheet_2', 'x_pressure', 'float', NULL, NULL, '{"en_US": "Pressure"}', NULL, false, true, NULL),
  (5, 'x_sheet_2', 'x_count', 'integer', NULL, NULL, '{"en_US": "Radiators"}', NULL, false, true, NULL),
  (6, 'x_sheet_2', 'x_kind', 'selection', NULL, NULL, '{"en_US": "Condition"}', NULL, false, true,
   '[["a", {"en_US": "Good"}], ["b", {"en_US": "Bad"}], ["c", {"en_US": "Bad"}]]'),
  (7, 'x_sheet_2', 'x_next', 'date', NULL, NULL, '{"en_US": "Next visit"}', NULL, false, true, NULL),
  (8, 'x_sheet_2', 'x_when', 'datetime', NULL, NULL, '{"en_US": "Gas on at"}', NULL, false, true, NULL),
  (9, 'x_sheet_2', 'x_serial', 'char', NULL, NULL, '{"en_US": "Serial number"}', NULL, false, true, NULL),
  (10, 'x_sheet_2', 'x_notes', 'html', NULL, NULL, '{"en_US": "Remarks"}', NULL, false, true, NULL),
  (11, 'x_sheet_2', 'x_fitter', 'many2one', 'res.partner', NULL, '{"en_US": "Helped by"}', NULL, false, true, NULL),
  (12, 'x_sheet_2', 'x_tags', 'many2many', 'project.tags', NULL, '{"en_US": "Kinds"}', NULL, false, true, NULL),
  (13, 'x_sheet_2', 'x_lines', 'one2many', 'x_sheet_2_line', 'x_sheet_id', '{"en_US": "Parts used"}', NULL, false, true, NULL),
  (14, 'x_sheet_2', 'x_photo', 'binary', NULL, NULL, '{"en_US": "Photo of the label"}', NULL, false, true, NULL),
  (15, 'x_sheet_2', 'x_sign', 'binary', NULL, NULL, '{"en_US": "Tenant"}', NULL, false, true, NULL),
  (16, 'x_sheet_2', 'x_pdf', 'binary', NULL, NULL, '{"en_US": "Certificate"}', NULL, false, true, NULL),
  (17, 'x_sheet_2', 'x_pdf_name', 'char', NULL, NULL, '{"en_US": "File name"}', NULL, false, true, NULL),
  (18, 'x_sheet_2', 'x_other', 'binary', NULL, NULL, '{"en_US": "Second photo"}', NULL, false, true, NULL),
  (19, 'x_sheet_2', 'x_hidden', 'char', NULL, NULL, '{"en_US": "Old remark"}', NULL, false, true, NULL),
  (20, 'x_sheet_2', 'x_street', 'char', NULL, NULL, '{"en_US": "Street"}', NULL, false, false, NULL),
  (30, 'x_sheet_2_line', 'x_sheet_id', 'many2one', 'x_sheet_2', NULL, '{"en_US": "Sheet"}', NULL, false, true, NULL),
  (31, 'x_sheet_2_line', 'x_part', 'char', NULL, NULL, '{"en_US": "Part"}', NULL, false, true, NULL),
  (32, 'x_sheet_2_line', 'x_pieces', 'integer', NULL, NULL, '{"en_US": "Pieces"}', NULL, false, true, NULL),
  (33, 'x_sheet_2_line', 'x_file', 'binary', NULL, NULL, '{"en_US": "Drawing"}', NULL, false, true, NULL),
  (40, 'x_sheet_3', 'x_project_task_id', 'many2one', 'project.task', NULL, '{"en_US": "Task"}', NULL, true, true, NULL),
  (41, 'x_sheet_3', 'x_text', 'text', NULL, NULL, '{"en_US": "Report"}', NULL, false, true, NULL),
  (50, 'x_sheet_5', 'x_check_id', 'many2one', 'quality.check', NULL, '{"en_US": "Check"}', NULL, true, true, NULL),
  (51, 'x_sheet_5', 'x_gloss', 'float', NULL, NULL, '{"en_US": "Gloss"}', NULL, false, true, NULL);
-- The form, and what Studio did to it: another order, a name of its own, what is required.
INSERT INTO oom_enterprise.shown VALUES (71, 'x_sheet_2', NULL, 16, to_jsonb('{"en_US": ""}'::jsonb)),
  (72, 'x_sheet_2', 71, 99, NULL), (73, 'x_sheet_2', 71, 100, NULL);
UPDATE oom_enterprise.shown SET arch = jsonb_build_object('en_US', '<form><sheet><h1 invisible="1"><field name="x_name"/></h1>
  <group><field name="x_project_task_id"/></group>
  <group string="Before"><field name="x_ok"/><field name="x_serial"/><field name="x_pressure"/><field name="x_count"/><field name="x_kind"/><field name="x_street"/></group>
  <notebook><page string="After"><group string="Pictures"><field name="x_photo" widget="image"/><field name="x_other" widget="image"/>
  <field name="x_pdf" filename="x_pdf_name"/><field name="x_pdf_name" invisible="1"/></group>
  <field name="x_lines"><list><field name="x_part"/><field name="x_pieces"/></list></field><field name="x_next"/><field name="x_when"/>
  <field name="x_fitter"/><field name="x_tags"/><field name="x_notes"/><field name="x_sign" widget="signature"/></page></notebook></sheet></form>') WHERE id = 71;
UPDATE oom_enterprise.shown SET arch = jsonb_build_object('en_US', '<data><xpath expr="//field[@name=''x_serial'']" position="before"><field name="x_pressure" position="move"/></xpath>
  <xpath expr="//field[@name=''x_pressure'']" position="attributes"><attribute name="required">1</attribute><attribute name="string">Pressure in bar</attribute></xpath></data>') WHERE id = 72;
UPDATE oom_enterprise.shown SET arch = jsonb_build_object('en_US', '<xpath expr="//field[@name=''x_gone'']" position="after"><field name="x_hidden"/></xpath>') WHERE id = 73;

CREATE TABLE oom_enterprise.e_x_sheet_2 (id int, x_name text, x_project_task_id int, x_ok bool, x_pressure float, x_count int, x_kind text,
  x_next date, x_when timestamp, x_serial text, x_notes text, x_fitter int, x_pdf_name text, x_hidden text,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_x_sheet_2 VALUES
  (1, 'Yearly service', 9401, true, 1.75, 0, 'c', '2025-04-01', '2024-04-01 08:30:00', 'SN 12', '<p>All <b>fine</b></p><p>See you</p>', 9102,
   'cert.pdf', 'from before', 9102, '2024-04-01 09:30:00', 9102, '2024-04-01 10:00:00'),
  (2, 'Boiler', 9402, false, NULL, NULL, 'z', NULL, NULL, NULL, NULL, 999999, NULL, NULL, 9102, '2024-05-02 09:30:00', 9102, '2024-05-02 10:00:00'),
  (3, 'Letter', 9405, true, 3, 1, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 2, '2024-05-02 09:30:00', 2, '2024-05-02 10:00:00');
CREATE TABLE oom_enterprise.e_x_sheet_2_line (id int, x_sheet_id int, x_part text, x_pieces int);
INSERT INTO oom_enterprise.e_x_sheet_2_line VALUES (1, 1, 'Valve', 2), (2, 1, 'Seal', 1);
CREATE TABLE oom_enterprise.e_x_sheet_3 (id int, x_project_task_id int, x_text text, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_x_sheet_3 VALUES (1, 9401, E'First line\nSecond line', 2, '2020-05-02 09:30:00', 2, '2020-05-02 10:00:00');
CREATE TABLE oom_enterprise.e_x_sheet_5 (id int, x_check_id int, x_gloss float);
INSERT INTO oom_enterprise.e_x_sheet_5 VALUES (1, 77, 80), (2, 78, 82);
CREATE TABLE oom_enterprise.e_x_sheet_2_project_tags_rel (x_sheet_2_id int, project_tags_id int);
INSERT INTO oom_enterprise.e_x_sheet_2_project_tags_rel VALUES (1, 9301), (1, 9302);
SELECT oom_enterprise.keep(t) FROM unnest(ARRAY['x_sheet_2', 'x_sheet_2_line', 'x_sheet_3', 'x_sheet_5']) t;
SELECT oom_enterprise.keep('x_sheet_2_project_tags_rel', 'pairs');
UPDATE oom_enterprise.tables SET model = name WHERE name LIKE 'x\_sheet%' AND kind = 'table';
INSERT INTO oom_enterprise.fields VALUES ('x_sheet_2', 'x_tags', 'many2many', 'project.tags', 'Kinds', 'manual',
  'x_sheet_2_project_tags_rel', 'x_sheet_2_id', 'project_tags_id');

-- The files. The picture is a square of 8 by 8.
INSERT INTO ir_attachment (id, name, res_model, res_id, res_field, type, db_datas, mimetype, company_id)
SELECT i, f, m, r, f, 'binary', decode(d, 'base64'), 'image/png', 1 FROM (VALUES
  (9900201, 'oom:x_sheet_2', 1, 'x_photo', NULL), (9900202, 'oom:x_sheet_2', 1, 'x_sign', NULL),
  (9900203, 'oom:x_sheet_2', 1, 'x_other', 'bm8gcGljdHVyZQ=='), (9900204, 'oom:x_sheet_2', 1, 'x_pdf', 'JVBERi0xLjQK'),
  (9900205, 'oom:x_sheet_2_line', 2, 'x_file', 'JVBERi0xLjQK'), (9900206, 'oom:x_sheet_5', 1, 'x_photo', NULL)
 ) v(i, m, r, f, given), LATERAL (SELECT coalesce(given,
  'iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAFElEQVR4nGPUiDrBgA0wYRUdtBIABbMBWhzDM6AAAAAASUVORK5CYII=') AS d) x;
INSERT INTO ir_attachment (id, name, res_model, res_id, type, db_datas, mimetype, company_id)
VALUES (9900207, 'loose.txt', 'oom:x_sheet_2', 1, 'binary', 'loose', 'text/plain', 1);
INSERT INTO mail_message (id, model, res_id, message_type, body, date, author_id)
VALUES (9900301, 'oom:x_sheet_2', 1, 'comment', '<p>Looked at it</p>', '2024-04-01 10:00:00', 9102);
