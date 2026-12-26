-- A small Enterprise Planning, as strip.sql leaves it. Every name is invented.
CREATE FUNCTION pg_temp.utc(wall timestamp, tz text) RETURNS timestamp LANGUAGE sql AS
  $$ SELECT wall AT TIME ZONE tz AT TIME ZONE 'UTC' $$;
INSERT INTO res_partner (id, name, email, complete_name, active, type, is_company, commercial_partner_id)
SELECT 9000 + i, 'Person ' || i, 'person' || i || '@pl.example.com', 'Person ' || i, true, 'contact', i = 9, 9000 + i
  FROM generate_series(1, 9) i;
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type)
SELECT 9000 + i, 'person' || i, 9000 + i, 1, true, false, 'email' FROM generate_series(1, 3) i;
INSERT INTO res_company_users_rel (cid, user_id) SELECT 1, 9000 + i FROM generate_series(1, 3) i;
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, 9000 + i FROM ir_model_data d, generate_series(1, 3) i WHERE d.module = 'base' AND d.name = 'group_user';
CREATE TABLE oom_enterprise.e_res_groups_users_rel (uid int, gid int, group_name text);
INSERT INTO oom_enterprise.e_res_groups_users_rel VALUES (9001, 61, 'planning.group_planning_manager'),
  (9001, 60, 'planning.group_planning_user'), (9002, 60, 'planning.group_planning_user');
SELECT oom_enterprise.keep('res_groups_users_rel', 'pairs');

-- 9101 to 9104 people, 9105 a machine, 9106 left.
UPDATE resource_calendar SET tz = 'Europe/Amsterdam' WHERE id = (SELECT resource_calendar_id FROM res_company WHERE id = 1);
INSERT INTO resource_resource (id, name, resource_type, user_id, tz, company_id, calendar_id, active, time_efficiency)
VALUES (9101, 'Person 1', 'user', 9001, 'Europe/Amsterdam', 1, NULL, true, 100),
       (9102, 'Person 2', 'user', 9002, 'Europe/Amsterdam', 1, NULL, true, 100),
       (9103, 'Person 3', 'user', NULL, 'America/New_York', 1, NULL, true, 100),
       (9105, 'Lathe', 'material', NULL, 'Europe/Amsterdam', 1, NULL, true, 100),
       (9106, 'Person 6', 'user', NULL, 'Europe/Amsterdam', 1, NULL, false, 100);
UPDATE resource_resource SET calendar_id = (SELECT resource_calendar_id FROM res_company WHERE id = 1) WHERE id > 9100;
DO $$ DECLARE i int; r int; BEGIN  -- employees by the columns this Odoo has
  FOREACH i IN ARRAY ARRAY[1, 2, 3, 6] LOOP
    INSERT INTO hr_employee (id, name, resource_id, company_id, active, user_id, work_email)
    VALUES (9200 + i, 'Person ' || i, 9100 + i, 1, i <> 6, CASE WHEN i < 3 THEN 9000 + i END, 'person' || i || '@pl.example.com');
    INSERT INTO hr_version (id, employee_id, name, company_id, active, date_version, last_modified_date, last_modified_uid, hr_responsible_id, resource_calendar_id,
                            marital, distance_home_work_unit, employee_type)
    VALUES (9200 + i, 9200 + i, 'v', 1, true, '2020-01-01', now(), 1, 1, (SELECT resource_calendar_id FROM res_company WHERE id = 1), 'single', 'kilometers', 'employee');
    UPDATE hr_employee SET current_version_id = 9200 + i WHERE id = 9200 + i;
  END LOOP;
END $$;

CREATE TABLE oom_enterprise.e_resource_resource (id int, color int, main_role int);
INSERT INTO oom_enterprise.e_resource_resource VALUES (9101, 3, 2), (9103, 1, 1);
SELECT oom_enterprise.keep('resource_resource', 'columns');
INSERT INTO oom_enterprise.fields VALUES ('resource.resource', 'main_role', 'many2one', 'planning.role', 'Default', 'base');
CREATE TABLE oom_enterprise.e_planning_role_of_resource (resource_resource_id int, planning_role_id int);
INSERT INTO oom_enterprise.e_planning_role_of_resource VALUES (9101, 1), (9101, 2), (9102, 1), (9106, 77), (99999, 1);
SELECT oom_enterprise.keep('planning_role_of_resource', 'pairs');

CREATE TABLE oom_enterprise.e_planning_role (id int, color int, sequence int, create_uid int, write_uid int, name jsonb,
  slot_properties_definition jsonb, active bool, create_date timestamp, write_date timestamp);
INSERT INTO oom_enterprise.e_planning_role VALUES
 (1, 4, 1, 9001, 2, '{"en_US": "Welder"}', '[{"name": "aa11", "type": "char", "string": "Badge"},
   {"name": "bb22", "type": "many2one", "comodel": "res.partner", "string": "Customer"},
   {"name": "cc33", "type": "many2one", "comodel": "planning.role", "string": "Other role"},
   {"name": "dd44", "type": "many2one", "comodel": "not.here", "string": "Gone"}]', true, '2025-01-01', '2025-01-02'),
 (2, NULL, NULL, 77777, NULL, '{"en_US": "Night"}', NULL, true, '2025-01-01', '2025-01-01'),
 (3, 1, 5, 2, 2, '{"en_US": "Old role"}', NULL, false, '2025-01-01', '2025-01-01');
SELECT oom_enterprise.keep('planning_role');

CREATE TABLE oom_enterprise.e_planning_slot_template (id int, sequence int, role_id int, duration_days int, active bool,
  start_time float, end_time float, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_planning_slot_template VALUES
 (1, 1, 1, 1, true, 8, 17.5, 2, '2025-01-01', 2, '2025-01-01'), (2, 2, 2, 1, true, 22, 6, 2, '2025-01-01', 2, '2025-01-01'),
 (3, NULL, NULL, 2, false, 9, 24, 2, '2025-01-01', 2, '2025-01-01'), (4, 4, NULL, 1, true, 25, 26, 2, '2025-01-01', 2, '2025-01-01');
SELECT oom_enterprise.keep('planning_slot_template');

CREATE TABLE oom_enterprise.e_planning_recurrency (id int, repeat_interval int, repeat_number int, company_id int, repeat_unit text,
  repeat_type text, repeat_until timestamp, last_generated_end_datetime timestamp, create_uid int, create_date timestamp,
  write_uid int, write_date timestamp);
CREATE TABLE oom_enterprise.e_planning_slot (id int, resource_id int, employee_id int, department_id int, user_id int, manager_id int,
  company_id int, role_id int, template_id int, previous_template_id int, recurrency_id int, access_token text, state text,
  slot_properties jsonb, name text, was_copied bool, request_to_switch bool, publication_warning bool, template_reset bool,
  start_datetime timestamp, end_datetime timestamp, allocated_hours float, allocated_percentage float, sale_line_id int,
  sale_order_id int, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
CREATE FUNCTION pg_temp.slot(id int, resource int, state text, start timestamp, stop timestamp, hours float, share float,
  role int DEFAULT NULL, repeat int DEFAULT NULL, note text DEFAULT NULL) RETURNS void LANGUAGE sql AS $$
  INSERT INTO oom_enterprise.e_planning_slot (id, resource_id, state, start_datetime, end_datetime, allocated_hours,
    allocated_percentage, role_id, recurrency_id, name, company_id, access_token, was_copied, create_uid, create_date, write_uid, write_date)
  VALUES (id, resource, state, start, stop, hours, share, role, repeat, note, 1, 'tok' || id, false, 9001, '2025-06-01 08:00', 9001,
          '2025-06-02 08:00') $$;
SELECT pg_temp.slot(1, 9101, 'published', '2025-07-01 07:00', '2025-07-01 15:30', 7.77, 91.41, 1, NULL, 'Bring the key'),
       pg_temp.slot(2, 9102, 'draft', '2025-07-01 20:00', '2025-07-02 04:00', 8, 100, 2),
       pg_temp.slot(3, NULL, 'published', now()::timestamp(0) + interval '20 days', now()::timestamp(0) + interval '20 days 8 hours', 8, 100, 1),
       pg_temp.slot(4, 9105, 'published', '2025-07-01 07:00', '2025-07-09 15:00', 56, 100),
       pg_temp.slot(5, 9102, 'published', now()::timestamp(0) + interval '21 days', now()::timestamp(0) + interval '21 days 8 hours', 3, 37.5),
       pg_temp.slot(6, 9106, 'published', '2025-07-01 07:00', '2025-07-01 15:00', 8, 100),
       pg_temp.slot(7, 88888, 'published', '2025-07-01 07:00', '2025-07-01 15:00', 8, 100),  -- a machine that is gone
       pg_temp.slot(8, 9101, 'waiting', '2025-07-02 07:00', '2025-07-02 15:00', 8, 5000),  -- a word and a share we do not know
       pg_temp.slot(9, 9101, 'draft', NULL, NULL, 8, 100),
       pg_temp.slot(10, 9101, 'draft', '2025-07-02 07:00', '2025-07-02 07:00', 0, NULL),
       pg_temp.slot(11, 9101, NULL, '2025-07-03 07:00', '2025-07-03 15:00', NULL, NULL);
UPDATE oom_enterprise.e_planning_slot SET slot_properties = '{"aa11": "B-7", "bb22": 9009, "cc33": 2, "dd44": 5}', template_id = 1,
  previous_template_id = 2, was_copied = true, sale_line_id = 5, sale_order_id = 6 WHERE id = 1;
UPDATE oom_enterprise.e_planning_slot SET publication_warning = true, request_to_switch = true, name = 'Moved', role_id = 1,
  slot_properties = '{"aa11": "B-9"}' WHERE id = 5;
UPDATE oom_enterprise.e_planning_slot SET publication_warning = true WHERE id = 3;  -- an open shift
UPDATE oom_enterprise.e_planning_slot SET publication_warning = true, template_id = 4, create_uid = 77777, company_id = 555 WHERE id = 2;

-- 1: every week since before the clock change, one moved, one deleted, one with a note of its own, the last one deleted.
INSERT INTO oom_enterprise.e_planning_recurrency SELECT 1, 1, NULL, 1, 'week', 'forever', NULL,
  pg_temp.utc('2026-03-02 17:00', 'Europe/Amsterdam') + n * interval '7 days', 2, '2026-02-01', 2, '2026-02-01'
  FROM (SELECT (extract(epoch FROM now() + interval '100 days' - '2026-03-02'::timestamptz) / 604800)::int AS n) x;
SELECT pg_temp.slot(1000 + n, 9101, 'published', pg_temp.utc('2026-03-02 09:00'::timestamp + n * interval '7 days', 'Europe/Amsterdam'),
                    pg_temp.utc('2026-03-02 17:00'::timestamp + n * interval '7 days', 'Europe/Amsterdam'), 8, 100, 1, 1)
  FROM generate_series(0, (extract(epoch FROM now() + interval '100 days' - '2026-03-02'::timestamptz) / 604800)::int - 1) n;
DELETE FROM oom_enterprise.e_planning_slot WHERE id = 1007;
UPDATE oom_enterprise.e_planning_slot SET start_datetime = start_datetime + interval '1 day 1 hour', end_datetime = end_datetime + interval '1 day 1 hour'
 WHERE id IN (1000, 1005);
UPDATE oom_enterprise.e_planning_slot SET name = 'Audit' WHERE id = 1010;
-- 2: the last day of every month in New York, until a day that is past the last one that was made.
INSERT INTO oom_enterprise.e_planning_recurrency VALUES (2, 1, NULL, 1, 'month', 'until', now() + interval '3 years', NULL, 2, '2026-01-01', 2, '2026-01-01');
SELECT pg_temp.slot(2000 + n, 9103, 'draft', pg_temp.utc('2026-01-31 08:00'::timestamp + n * interval '1 month', 'America/New_York'),
                    pg_temp.utc('2026-01-31 12:00'::timestamp + n * interval '1 month', 'America/New_York'), 4, 100, NULL, 2)
  FROM generate_series(1, ((now()::date - '2026-01-31') / 30) + 3) n;  -- begins in February
-- 3: six times, all made; 4: nothing left of it; 5: a unit we do not know; 6: forever, but nobody made one since long; 7: twelve times, five made
INSERT INTO oom_enterprise.e_planning_recurrency VALUES
 (3, 2, 6, 1, 'day', 'x_times', NULL, '2025-03-11 16:00', 2, '2025-01-01', 2, '2025-01-01'),
 (4, 1, NULL, 1, 'week', 'forever', NULL, NULL, 2, '2025-01-01', 2, '2025-01-01'),
 (5, 1, NULL, 1, 'quarter', 'forever', NULL, NULL, 2, '2025-01-01', 2, '2025-01-01'),
 (6, 1, NULL, 1, 'day', 'forever', NULL, '2025-02-05 16:00', 2, '2025-01-01', 2, '2025-01-01'),
 (7, 1, 12, 1, 'week', 'x_times', NULL, NULL, 2, '2025-01-01', 2, '2025-01-01');
SELECT pg_temp.slot(3000 + n, 9101, 'published', '2025-03-01 08:00'::timestamp + n * interval '2 days', '2025-03-01 16:00'::timestamp + n * interval '2 days',
                    8, 100, NULL, 3) FROM generate_series(0, 5) n;
SELECT pg_temp.slot(5000 + n, 9101, 'draft', '2025-03-01 08:00'::timestamp + n * interval '91 days', '2025-03-01 16:00'::timestamp + n * interval '91 days',
                    8, 100, NULL, 5) FROM generate_series(0, 1) n;
SELECT pg_temp.slot(6000 + n, 9102, 'published', '2025-02-01 08:00'::timestamp + n * interval '1 day', '2025-02-01 16:00'::timestamp + n * interval '1 day',
                    8, 100, NULL, 6) FROM generate_series(0, 4) n;
SELECT pg_temp.slot(7000 + n, NULL, 'draft', pg_temp.utc(date_trunc('day', now())::timestamp + interval '30 hours' + n * interval '7 days', 'Europe/Amsterdam'),
                    pg_temp.utc(date_trunc('day', now())::timestamp + interval '38 hours' + n * interval '7 days', 'Europe/Amsterdam'), 8, 100, 1, 7)
  FROM generate_series(0, 4) n;
SELECT pg_temp.slot(7010, NULL, 'draft', start_datetime, end_datetime, 8, 100, 1, 7), pg_temp.slot(8000, 9101, 'draft', start_datetime, end_datetime, 8, 100, 1, 999)
  FROM oom_enterprise.e_planning_slot WHERE id = 7000;  -- the same moment twice, and a repeat that is not there
-- A large one
SELECT pg_temp.slot(20000 + n, 9105, 'published', '2024-01-01 08:00'::timestamp + n * interval '10 minutes', '2024-01-01 09:00'::timestamp + n * interval '10 minutes', 1, 100)
  FROM generate_series(1, 20000) n;
SELECT oom_enterprise.keep('planning_slot'), oom_enterprise.keep('planning_recurrency');

CREATE TABLE oom_enterprise.e_planning_planning (id int, company_id int, access_token text, include_unassigned bool, start_datetime timestamp,
  end_datetime timestamp, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_planning_planning VALUES
 (1, 1, 'aaaa', true, '2025-06-29 22:00', '2025-07-06 22:00', 9001, '2025-06-20 10:00', 9001, '2025-06-20 10:00'),
 (2, 444, 'bbbb', NULL, NULL, NULL, 2, '2025-06-21', 2, '2025-06-21');
SELECT oom_enterprise.keep('planning_planning');
INSERT INTO mail_message (id, model, res_id, message_type, body, date) VALUES (9900001, 'oom:planning.slot', 1, 'comment', '<p>Said on a shift</p>', '2026-01-02');
