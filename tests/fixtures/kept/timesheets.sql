-- Hours of a small Enterprise Timesheets, as strip.sql leaves it. Every name is invented.
ALTER TABLE res_partner ALTER autopost_bills SET DEFAULT 'ask';
ALTER TABLE project_project ALTER billing_type SET DEFAULT 'not_billable';
INSERT INTO res_partner (id, name, email, complete_name, active, type, is_company, commercial_partner_id)
SELECT 9000 + i, 'Person ' || i, 'person' || i || '@ts.example.com', 'Person ' || i, true, 'contact', false, 9000 + i FROM generate_series(1, 5) i;
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type)
SELECT 9000 + i, 'person' || i, 9000 + i, 1, true, false, 'email' FROM generate_series(1, 5) i;
INSERT INTO res_company_users_rel (cid, user_id) SELECT 1, 9000 + i FROM generate_series(1, 5) i;
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, 9000 + i FROM ir_model_data d, generate_series(1, 5) i
 WHERE (d.module = 'base' AND d.name = 'group_user') OR (d.module = 'hr_timesheet' AND d.name = 'group_hr_timesheet_user')
    OR (i = 1 AND d.module = 'hr_timesheet' AND d.name = 'group_hr_timesheet_approver');
INSERT INTO resource_resource (id, name, resource_type, user_id, tz, company_id, calendar_id, active, time_efficiency)
SELECT 9100 + i, 'Person ' || i, 'user', 9000 + i, 'Europe/Amsterdam', 1, c.resource_calendar_id, true, 100 FROM generate_series(1, 4) i, res_company c WHERE c.id = 1;
DO $$ DECLARE i int; BEGIN
  FOREACH i IN ARRAY ARRAY[1, 2, 3, 4] LOOP
    INSERT INTO hr_employee (id, name, resource_id, company_id, active, user_id, work_email, create_date)
    VALUES (9200 + i, 'Person ' || i, 9100 + i, 1, true, 9000 + i, 'person' || i || '@ts.example.com', '2025-01-01');
    INSERT INTO hr_version (id, employee_id, name, company_id, active, date_version, last_modified_date, last_modified_uid, hr_responsible_id, resource_calendar_id,
                            marital, distance_home_work_unit, employee_type)
    VALUES (9200 + i, 9200 + i, 'v', 1, true, '2020-01-01', now(), 1, 1, (SELECT resource_calendar_id FROM res_company WHERE id = 1), 'single', 'kilometers', 'employee');
    UPDATE hr_employee SET current_version_id = 9200 + i WHERE id = 9200 + i;
  END LOOP;
END $$;
INSERT INTO mail_alias (id, alias_model_id, alias_defaults, alias_contact) SELECT 9201, m.id, '{}', 'everyone' FROM ir_model m WHERE m.model = 'project.task';
INSERT INTO account_analytic_account (id, name, plan_id, company_id, active) SELECT 9601, '{"en_US": "Works"}', min(id), 1, true FROM account_analytic_plan;
INSERT INTO project_project (id, name, alias_id, active, company_id, privacy_visibility, last_update_status, allow_timesheets, account_id)
VALUES (9201, '{"en_US": "Works"}', 9201, true, 1, 'employees', 'to_define', true, 9601);
INSERT INTO project_task (id, name, project_id, company_id, active, state, priority) VALUES (9401, 'Weld', 9201, 1, true, '01_in_progress', '0'),
  (9402, 'Private', NULL, 1, true, '01_in_progress', '0');

-- 1, 2 validated; 3 open in a closed week; 4 open; 5 time off that was validated; 6 no timesheet at all.
INSERT INTO account_analytic_line (id, name, date, company_id, currency_id, account_id, project_id, task_id, employee_id, user_id, unit_amount, amount, pan_approval_state)
SELECT 9500 + i, 'Work ' || i, d::date, 1, c.currency_id, 9601, CASE WHEN i < 6 THEN 9201 END, CASE WHEN i < 6 THEN 9401 END, 9202, 9002, h, h * -33.33, s
  FROM res_company c, (VALUES (1, '2026-03-02', 7.25, 'open'), (2, '2026-03-03', 8, 'open'), (3, '2026-03-04', 1.5, 'open'),
    (4, '2026-03-12', 2, 'open'), (5, '2026-03-05', 8, 'time_off'), (6, '2026-03-02', 1, 'open')) v(i, d, h, s) WHERE c.id = 1;
CREATE TABLE oom_enterprise.e_account_analytic_line (id int, validated bool);
INSERT INTO oom_enterprise.e_account_analytic_line VALUES (9501, true), (9502, true), (9503, false), (9504, false), (9505, true), (9506, true);
SELECT oom_enterprise.keep('account_analytic_line', 'columns');
CREATE TABLE oom_enterprise.e_hr_employee (id int, last_validated_timesheet_date date, timesheet_manager_id int);
INSERT INTO oom_enterprise.e_hr_employee VALUES (9201, NULL, NULL), (9202, '2026-03-08', 9001), (9203, NULL, 9002), (99999, '2026-03-08', 9001);
SELECT oom_enterprise.keep('hr_employee', 'columns');
CREATE TABLE oom_enterprise.e_res_company (id int, timesheet_mail_allow bool, timesheet_mail_delay int, timesheet_mail_interval text, timesheet_mail_nextdate timestamp,
  timesheet_mail_employee_allow bool, timesheet_mail_employee_delay int, timesheet_mail_employee_interval text, timesheet_mail_employee_nextdate timestamp);
INSERT INTO oom_enterprise.e_res_company VALUES (1, false, 3, 'weeks', NULL, true, 45, 'months', '2026-03-01');
SELECT oom_enterprise.keep('res_company', 'columns');
INSERT INTO ir_config_parameter (key, value) VALUES ('stand_in.timesheet_min_duration', '10'), ('stand_in.timesheet_rounding', '15');
-- 1 runs on a task, 2 is an older one of the same person, 3 is paused, 4 is on nothing we have, 5 is of who is no employee, 6 runs on a line of hours.
CREATE TABLE oom_enterprise.e_timer_timer (id int, timer_start timestamp, timer_pause timestamp, res_model text, res_id int, user_id int);
INSERT INTO oom_enterprise.e_timer_timer SELECT i, date_trunc('second', now() AT TIME ZONE 'UTC') - m * interval '1 minute', CASE WHEN i = 3 THEN now() AT TIME ZONE 'UTC' END, r, n, u
  FROM (VALUES (1, 50, 'project.task', 9401, 9002), (2, 90, 'project.task', 9401, 9002), (3, 30, 'project.task', 9401, 9003), (4, 30, 'project.task', 9402, 9003),
    (5, 30, 'project.task', 9401, 9005), (6, 20, 'account.analytic.line', 9504, 9004)) v(i, m, r, n, u);
SELECT oom_enterprise.keep('timer_timer');
CREATE TABLE oom_enterprise.test_before AS SELECT (SELECT coalesce(max(id), 0) FROM mail_mail) AS mail,
  (SELECT md5(string_agg(concat_ws('|', id, date, unit_amount, amount, name, task_id), ',' ORDER BY id)) FROM account_analytic_line) AS hours;
SELECT setval(pg_get_serial_sequence(t, 'id'), 100000) FROM unnest(ARRAY['res_partner', 'res_users', 'account_analytic_line', 'project_task', 'hr_employee', 'hr_version']) t;
