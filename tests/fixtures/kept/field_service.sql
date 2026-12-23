-- A small Enterprise field service, as strip.sql leaves it. Every name is invented.
-- Install with it: project, fieldservice_project, hr_timesheet. Without project only the rights
-- are there to carry.
DO $$ BEGIN  -- required once Invoicing is installed
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'res_partner' AND column_name = 'autopost_bills') THEN
    ALTER TABLE res_partner ALTER autopost_bills SET DEFAULT 'ask';
  END IF;
END $$;
INSERT INTO res_partner (id, name, complete_name, email, phone, street, city, active, type, is_company, commercial_partner_id)
VALUES (9101, 'Robin Fitter', 'Robin Fitter', 'robin@fsm.example.com', NULL, NULL, NULL, true, 'contact', false, 9101),
       (9103, 'Kim Boss', 'Kim Boss', 'kim@fsm.example.com', NULL, NULL, NULL, true, 'contact', false, 9103),
       (9104, 'Lou Office', 'Lou Office', 'lou@fsm.example.com', NULL, NULL, NULL, true, 'contact', false, 9104),
       (9102, 'Sam Fitter', 'Sam Fitter', 'sam@fsm.example.com', NULL, NULL, NULL, true, 'contact', false, 9102),
       (9110, 'Lakeside Hotel', 'Lakeside Hotel', 'desk@lakeside.example.com', '+31 10 000 0010', 'Lake Road 1', 'Lakeside', true, 'contact', true, 9110),
       (9111, 'Boiler house', 'Lakeside Hotel, Boiler house', NULL, NULL, 'Lake Road 3', 'Lakeside', true, 'delivery', false, 9110);
UPDATE res_partner SET parent_id = 9110 WHERE id = 9111;
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type)
VALUES (9101, 'robin', 9101, 1, true, false, 'email'), (9102, 'sam', 9102, 1, true, false, 'email'),
       (9103, 'kim', 9103, 1, true, false, 'email'), (9104, 'lou', 9104, 1, true, false, 'email');
INSERT INTO res_company_users_rel (cid, user_id) VALUES (1, 9101), (1, 9102), (1, 9103), (1, 9104);
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, u.id FROM ir_model_data d, res_users u
 WHERE d.module = 'base' AND d.name = 'group_user' AND u.id IN (9101, 9102, 9103, 9104);
-- Who had Field Service in Enterprise: Kim ran it, Sam and Lou used it, Robin only got jobs.
CREATE TABLE oom_enterprise.e_res_groups_users_rel (uid int, gid int, group_name text);
INSERT INTO oom_enterprise.e_res_groups_users_rel VALUES (9103, 71, 'industry_fsm.group_fsm_manager'),
  (9103, 70, 'industry_fsm.group_fsm_user'), (9102, 70, 'industry_fsm.group_fsm_user'),
  (9104, 70, 'industry_fsm.group_fsm_user'), (9104, 88, 'planning.group_planning_user'), (999999, 70, 'industry_fsm.group_fsm_user');
SELECT oom_enterprise.keep('res_groups_users_rel', 'pairs');

DO $fixture$ BEGIN
IF to_regclass('project_task') IS NULL THEN RETURN; END IF;
-- Everybody is off on a day in the middle of a long job.
INSERT INTO resource_calendar_leaves (name, company_id, date_from, date_to, time_type)
VALUES ('Works closed', 1, '2031-03-05 00:00:00', '2031-03-05 23:00:00', 'leave');

INSERT INTO res_partner (id, name, complete_name, active, type, is_company, commercial_partner_id)
VALUES (9120, 'South Branch', 'South Branch', true, 'contact', true, 9120);
CREATE TEMP TABLE branch AS SELECT * FROM res_company WHERE id = 1;
UPDATE branch SET id = 9002, name = 'South Branch', partner_id = 9120, parent_path = '9002/';
INSERT INTO res_company SELECT * FROM branch;
-- Projects and tasks are Community's own and are still there.
INSERT INTO mail_alias (id, alias_model_id, alias_defaults, alias_contact)
SELECT i, m.id, '{}', 'everyone' FROM ir_model m, generate_series(9201, 9203) i WHERE m.model = 'project.task';
INSERT INTO project_project (id, name, alias_id, active, company_id, privacy_visibility, last_update_status, date_start, allow_timesheets)
VALUES (9201, '{"en_US": "On-site visits"}', 9201, true, 1, 'followers', 'to_define', NULL, true),
       (9202, '{"en_US": "Office work"}', 9202, true, 1, 'followers', 'to_define', NULL, true),
       (9203, '{"en_US": "On-site visits"}', 9203, true, 9002, 'followers', 'to_define', NULL, true);
INSERT INTO account_analytic_account (id, name, plan_id, company_id, active)
SELECT 9601, '{"en_US": "On-site visits"}', min(id), 1, true FROM account_analytic_plan;
UPDATE project_project SET account_id = 9601 WHERE id = 9201;
INSERT INTO project_tags (id, name, color) VALUES (9301, '{"en_US": "Heating"}', 3);
INSERT INTO project_task (id, name, description, project_id, partner_id, company_id, active, state, priority, color,
                          date_deadline, date_end, effective_hours, create_uid, create_date, write_date)
VALUES (9401, 'Boiler makes noise', '<p>In the cellar.</p>', 9201, 9111, 1, true, '01_in_progress', '1', 0,
        date_trunc('hour', now()::timestamp) + interval '2 hours', NULL, 0, 9101, '2024-05-02 08:00:00', '2024-05-03 08:00:00'),
       (9402, 'Yearly service', NULL, 9201, 9110, 1, true, '1_done', '0', 0,
        '2024-04-01 11:00:00', '2024-04-01 10:45:00', 1.5, 9102, '2024-03-01 08:00:00', '2024-04-01 10:45:00'),
       (9403, 'Called off', NULL, 9201, NULL, 1, true, '1_canceled', '0', 0, NULL, NULL, 0, 2, '2024-03-05 08:00:00', '2024-03-05 08:00:00'),
       (9404, 'Not planned yet', NULL, 9201, 9110, 1, true, '01_in_progress', '0', 0, '2031-01-01 11:00:00', NULL, 0, 2, '2024-06-01 08:00:00', '2024-06-01 08:00:00'),
       (9406, 'New roof', NULL, 9203, NULL, 9002, true, '01_in_progress', '0', 0, '2031-03-07 16:00:00', NULL, 0, 2, '2024-06-02 08:00:00', '2024-06-02 08:00:00'),
       (9407, 'Forgotten', NULL, 9201, 9110, 1, false, '01_in_progress', '0', 0, NULL, NULL, 2, 2, '2019-06-01 08:00:00', '2019-06-01 08:00:00'),
       (9408, 'Old and done', NULL, 9201, 9110, 1, false, '1_done', '0', 0, NULL, '2019-07-01 08:00:00', 0, 2, '2019-06-02 08:00:00', '2019-07-01 08:00:00'),
       (9405, 'Write the newsletter', NULL, 9202, NULL, 1, true, '01_in_progress', '0', 0, NULL, NULL, 0, 2, '2024-06-01 08:00:00', '2024-06-01 08:00:00');
INSERT INTO project_task_user_rel (task_id, user_id) VALUES (9401, 9101), (9401, 9102), (9402, 9102);
INSERT INTO project_tags_project_task_rel (project_task_id, project_tags_id) VALUES (9401, 9301);
INSERT INTO account_analytic_line (id, name, date, unit_amount, amount, company_id, project_id, task_id)
VALUES (9501, 'Serviced', '2024-04-01', 1.5, 0, 1, 9201, 9402);

-- Enterprise's columns on them.
CREATE TABLE oom_enterprise.e_project_project (id int, is_fsm bool);
INSERT INTO oom_enterprise.e_project_project VALUES (9201, true), (9202, false), (9203, true);
PERFORM oom_enterprise.keep('project_project', 'columns');
CREATE TABLE oom_enterprise.e_timer_timer (id int, res_model text, res_id int, timer_start timestamp);
INSERT INTO oom_enterprise.e_timer_timer VALUES (1, 'project.task', 9401, now()), (2, 'project.task', 9405, now()), (3, 'project.task', 9402, NULL);
PERFORM oom_enterprise.keep('timer_timer');
CREATE TABLE oom_enterprise.e_project_task (id int, planned_date_begin timestamp, fsm_done bool,
  worksheet_template_id int, worksheet_signed_by text, partner_zip text);
INSERT INTO oom_enterprise.e_project_task VALUES
 (9401, date_trunc('hour', now()::timestamp), false, 2, NULL, '1234'),
 (9402, '2024-04-01 09:00:00', true, 2, 'Pat Porter', NULL),
 (9406, '2031-03-04 08:00:00', false, NULL, NULL, NULL),
 (9405, '2024-06-03 09:00:00', false, NULL, NULL, NULL);
PERFORM oom_enterprise.keep('project_task', 'columns');
-- The harness runs each step in a new container: files stay in the database.
INSERT INTO ir_config_parameter (key, value) VALUES ('ir_attachment.location', 'db');
-- The signature is a file on the task; the image is a dot.
INSERT INTO ir_attachment (id, name, res_model, res_id, res_field, type, db_datas, mimetype, company_id)
VALUES (9900101, 'worksheet_signature', 'project.task', 9402, 'worksheet_signature', 'binary', decode(
 'iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAFElEQVR4nGPUiDrBgA0wYRUdtBIABbMBWhzDM6AAAAAASUVORK5CYII=', 'base64'), 'image/png', 1);

-- A worksheet: a custom model with a link to the task.
INSERT INTO ir_model (id, model, name, state, "order") VALUES
 (90001, 'x_project_task_worksheet_template_2', '{"en_US": "Service sheet"}', 'manual', 'id');
INSERT INTO ir_model_fields (model_id, model, name, field_description, ttype, relation, state, store, on_delete, copied) VALUES
 (90001, 'x_project_task_worksheet_template_2', 'x_name', '{"en_US": "Name"}', 'char', NULL, 'manual', true, NULL, true),
 (90001, 'x_project_task_worksheet_template_2', 'x_project_task_id', '{"en_US": "Task"}', 'many2one', 'project.task', 'manual', true, 'cascade', true),
 (90001, 'x_project_task_worksheet_template_2', 'x_studio_pressure', '{"en_US": "Pressure (bar)"}', 'float', NULL, 'manual', true, NULL, true),
 (90001, 'x_project_task_worksheet_template_2', 'x_studio_leak', '{"en_US": "Leak found"}', 'boolean', NULL, 'manual', true, NULL, true),
 (90001, 'x_project_task_worksheet_template_2', 'x_studio_remark', '{"en_US": "Remark"}', 'char', NULL, 'manual', true, NULL, true);
CREATE TABLE x_project_task_worksheet_template_2 (id serial PRIMARY KEY, x_name text, x_project_task_id int,
  x_studio_pressure float, x_studio_leak bool, x_studio_remark text,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO x_project_task_worksheet_template_2 (x_name, x_project_task_id, x_studio_pressure, x_studio_leak, x_studio_remark)
VALUES ('Sheet', 9402, 1.5, false, 'Valve <new>');
END $fixture$;
