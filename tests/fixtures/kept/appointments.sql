-- A small Enterprise Appointments, as strip.sql leaves it. Every name is invented.
INSERT INTO res_partner (id, name, email, complete_name, active, type, is_company, commercial_partner_id)
SELECT 9000 + i, 'Person ' || i, 'person' || i || '@ap.example.com', 'Person ' || i, true, 'contact', false, 9000 + i
  FROM generate_series(1, 9) i;
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type)
SELECT 9000 + i, 'person' || i, 9000 + i, 1, true, false, 'email' FROM generate_series(1, 3) i;
INSERT INTO res_company_users_rel (cid, user_id) SELECT 1, 9000 + i FROM generate_series(1, 3) i;
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, 9000 + i FROM ir_model_data d, generate_series(1, 3) i WHERE d.module = 'base' AND d.name = 'group_user';
-- The second may not change contacts, and does not get to with the right on Appointments.
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, i FROM ir_model_data d, (VALUES (9001), (9003)) v(i) WHERE d.module = 'base' AND d.name = 'group_partner_manager';
CREATE TABLE oom_enterprise.e_res_groups_users_rel (uid int, gid int, group_name text);
INSERT INTO oom_enterprise.e_res_groups_users_rel VALUES (9001, 61, 'appointment.group_appointment_manager'),
  (9002, 60, 'appointment.group_appointment_user'), (9003, 60, 'appointment.group_appointment_user');
SELECT oom_enterprise.keep('res_groups_users_rel', 'pairs');

INSERT INTO resource_resource (id, name, resource_type, tz, company_id, calendar_id, active, time_efficiency)
VALUES (9101, 'Table 1', 'material', 'Europe/Amsterdam', 1, NULL, true, 100),
       (9102, 'Table 2', 'material', 'Europe/Amsterdam', 1, NULL, true, 100);
CREATE FUNCTION pg_temp.log(t text) RETURNS void LANGUAGE plpgsql AS $$ BEGIN
  EXECUTE format('ALTER TABLE oom_enterprise.e_%s ADD create_uid int DEFAULT 9001, ADD write_uid int DEFAULT 9001,
    ADD create_date timestamp DEFAULT ''2025-01-01'', ADD write_date timestamp DEFAULT ''2025-01-02''', t);
  PERFORM oom_enterprise.keep(t); END $$;
CREATE FUNCTION pg_temp.many(m text, n text, r text, t text, a text, b text) RETURNS void LANGUAGE plpgsql AS $$ BEGIN
  INSERT INTO oom_enterprise.fields VALUES (m, n, 'many2many', r, n, 'base', t, a, b);
  EXECUTE format('CREATE TABLE oom_enterprise.e_%s (%s int, %s int)', t, a, b);
  PERFORM oom_enterprise.keep(t, 'pairs'); END $$;

CREATE TABLE oom_enterprise.e_appointment_resource (id int, resource_id int, name text, active bool, sequence int, description jsonb,
  capacity int, shareable bool, company_id int, resource_calendar_id int);
INSERT INTO oom_enterprise.e_appointment_resource VALUES (1, 9101, 'Table 1', true, 1, '{"en_US": "<p>By the window</p>"}', 4, true, 1, NULL),
  (2, 9102, 'Table 2', true, 2, NULL, 2, false, 1, NULL);
SELECT pg_temp.log('appointment_resource');
SELECT pg_temp.many('appointment.resource', 'destination_resource_ids', 'appointment.resource', 'ap_combined', 'one', 'other');
INSERT INTO oom_enterprise.e_ap_combined VALUES (1, 2);

CREATE TABLE oom_enterprise.e_appointment_question (id int, name jsonb, active bool, sequence int, placeholder jsonb, question_type text,
  question_required bool, extra_comment jsonb, is_default bool, is_reusable bool);
INSERT INTO oom_enterprise.e_appointment_question VALUES (1, '{"en_US": "Which boiler?"}', true, 1, NULL, 'char', true, NULL, false, true),
  (2, '{"en_US": "Diet"}', true, 2, NULL, 'checkbox', false, NULL, false, true), (3, '{"en_US": "Colour"}', true, 3, NULL, 'select', false, NULL, true, true);
SELECT pg_temp.log('appointment_question');
CREATE TABLE oom_enterprise.e_appointment_answer (id int, name jsonb, question_id int, sequence int);
INSERT INTO oom_enterprise.e_appointment_answer VALUES (5, '{"en_US": "Vegan"}', 2, 2), (6, '{"en_US": "No nuts"}', 2, 1);
SELECT pg_temp.log('appointment_answer');

CREATE TABLE oom_enterprise.e_appointment_type (id int, name jsonb, active bool, category text, is_published bool, message_intro jsonb,
  message_confirmation jsonb, location_id int, appointment_duration float, slot_creation_interval float, appointment_tz text,
  schedule_based_on text, is_auto_assign bool, is_date_first bool, event_videocall_source text, manual_confirmation_percentage float,
  booked_mail_template_id int, canceled_mail_template_id int, min_schedule_hours float, max_schedule_days int, min_cancellation_hours float,
  start_datetime timestamp, end_datetime timestamp, allow_guests bool, hide_duration bool, hide_timezone bool, show_avatars bool,
  manage_capacity bool, auto_confirm bool, sequence int, user_capacity int, max_bookings int);
INSERT INTO oom_enterprise.e_appointment_type VALUES
 (1, '{"en_US": "Intake"}', true, 'recurring', true, '{"en_US": "<p>Welcome</p>"}', NULL, 9009, 0.75, 0.25, 'Europe/Amsterdam', 'users', false, true,
  'discuss', 1, NULL, NULL, 2, 20, 4, NULL, NULL, true, false, true, true, false, true, 3, 2, 5),
 (2, '{"en_US": "Dinner"}', true, 'recurring', false, NULL, NULL, NULL, 2, 0.5, 'Not/There', 'resources', true, false, NULL, 0.8, NULL, NULL,
  1, 30, 1, NULL, NULL, false, false, false, false, true, true, 4, 1, 0),
 (3, '{"en_US": "Old fair"}', true, 'punctual', false, NULL, NULL, NULL, 1, 0, 'UTC', 'users', true, false, NULL, 1, NULL, NULL,
  1, 30, 1, NULL, NULL, false, false, false, false, false, true, 5, 1, 0);
SELECT pg_temp.log('appointment_type');
SELECT pg_temp.many('appointment.type', 'staff_user_ids', 'res.users', 'ap_type_user', 'type', 'usr');
INSERT INTO oom_enterprise.e_ap_type_user VALUES (1, 9001), (1, 9002), (1, 77777), (3, 9001);
SELECT pg_temp.many('appointment.type', 'resource_ids', 'appointment.resource', 'ap_type_res', 'type', 'res');
INSERT INTO oom_enterprise.e_ap_type_res VALUES (2, 1), (2, 2);
SELECT pg_temp.many('appointment.type', 'question_ids', 'appointment.question', 'ap_type_q', 'type', 'q');
INSERT INTO oom_enterprise.e_ap_type_q VALUES (1, 1), (2, 2);
SELECT pg_temp.many('appointment.type', 'reminder_ids', 'calendar.alarm', 'ap_type_alarm', 'type', 'alarm');
INSERT INTO calendar_alarm (id, name, alarm_type, duration, interval, duration_minutes) VALUES
  (9001, '{"en_US": "Mail 1 day"}', 'email', 1, 'days', 1440), (9002, '{"en_US": "Mail 3 days"}', 'email', 3, 'days', 4320);
INSERT INTO oom_enterprise.e_ap_type_alarm VALUES (1, 9001), (2, 9001);
CREATE TABLE oom_enterprise.e_calendar_alarm (id int, default_for_new_appointment_type bool);
INSERT INTO oom_enterprise.e_calendar_alarm VALUES (9001, true), (9002, false);
SELECT oom_enterprise.keep('calendar_alarm', 'columns');

CREATE TABLE oom_enterprise.e_appointment_slot (id int, appointment_type_id int, allday bool, start_hour float, end_hour float,
  start_datetime timestamp, end_datetime timestamp, weekday text, slot_type text);
INSERT INTO oom_enterprise.e_appointment_slot VALUES (1, 1, false, 9, 17, NULL, NULL, '1', 'recurring'), (2, 1, false, 9, 12, NULL, NULL, '2', 'recurring'),
  (3, 2, false, 18, 0, NULL, NULL, '5', 'recurring'), (4, 1, false, 12, 9, NULL, NULL, '3', 'recurring'), (5, 1, false, 9, 12, NULL, NULL, '4', 'recurring');
SELECT pg_temp.log('appointment_slot');
SELECT pg_temp.many('appointment.slot', 'restrict_to_user_ids', 'res.users', 'ap_slot_user', 'slot', 'usr');
INSERT INTO oom_enterprise.e_ap_slot_user VALUES (2, 9002), (5, 77777);

CREATE TABLE oom_enterprise.e_appointment_invite (id int, short_code text, access_token text, resources_choice text);
INSERT INTO oom_enterprise.e_appointment_invite VALUES (1, 'intake', 'tok-1', 'all_assigned_resources'), (2, 'with-two', 'tok-2', 'specific_resources'),
  (3, 'a.b', 'tok-3', 'all_assigned_resources'), (4, 'everything', 'tok-4', NULL), (5, 'nobody', 'tok-5', 'specific_resources');
SELECT pg_temp.log('appointment_invite');
SELECT pg_temp.many('appointment.invite', 'appointment_type_ids', 'appointment.type', 'ap_inv_type', 'inv', 'type');
INSERT INTO oom_enterprise.e_ap_inv_type VALUES (1, 1), (2, 1), (3, 1), (5, 1);
SELECT pg_temp.many('appointment.invite', 'staff_user_ids', 'res.users', 'ap_inv_user', 'inv', 'usr');
INSERT INTO oom_enterprise.e_ap_inv_user VALUES (2, 9002), (5, 9003);

-- The meetings: 1 to come, 2 over, 3 cancelled, 4 a table, 5 archived but booked, 6 a type that is gone, 7 no length, 8 no status, 9 nobody booked.
INSERT INTO calendar_event (id, name, start, stop, allday, active, user_id, privacy, show_as, access_token, create_uid, create_date, write_uid, write_date)
SELECT 9000 + i, 'Meeting ' || i, d, d + CASE WHEN i = 7 THEN interval '0' ELSE interval '45 minutes' END, false, i NOT IN (3, 5), 9001, 'public',
       'busy', 'meet-' || i, 9001, '2025-02-01', 9001, '2025-02-02'
FROM generate_series(1, 9) i, LATERAL (SELECT date_trunc('hour', now() AT TIME ZONE 'UTC') + CASE WHEN i IN (2, 8) THEN -30 ELSE 10 END * interval '1 day' + i * interval '1 hour' AS d) x;
INSERT INTO calendar_event_res_partner_rel (calendar_event_id, res_partner_id)
SELECT 9000 + i, p FROM generate_series(1, 9) i, unnest(ARRAY[9001, 9005, 9006]) p WHERE i = 1 OR p < 9006;
INSERT INTO calendar_attendee (event_id, partner_id, state) SELECT calendar_event_id, res_partner_id, 'accepted' FROM calendar_event_res_partner_rel WHERE calendar_event_id > 9000;
INSERT INTO calendar_alarm_calendar_event_rel (calendar_event_id, calendar_alarm_id) VALUES (9001, 9001), (9004, 9002);
CREATE TABLE oom_enterprise.e_calendar_event (id int, appointment_type_id int, appointment_status text, appointment_booker_id int, appointment_invite_id int);
INSERT INTO oom_enterprise.e_calendar_event VALUES (9001, 1, 'booked', 9006, 1), (9002, 1, 'no_show', 9005, NULL), (9003, 1, 'cancelled', 9005, NULL),
  (9004, 2, 'request', NULL, NULL), (9005, 1, 'booked', 9005, NULL), (9006, 99, 'booked', 9005, NULL), (9007, 1, 'booked', 9005, NULL),
  (9008, 1, NULL, 9005, NULL), (9009, NULL, NULL, NULL, NULL);
SELECT oom_enterprise.keep('calendar_event', 'columns');
CREATE TABLE oom_enterprise.e_appointment_booking_line (id int, appointment_resource_id int, appointment_type_id int, calendar_event_id int,
  capacity_reserved int, capacity_used int, event_start timestamp, event_stop timestamp);
INSERT INTO oom_enterprise.e_appointment_booking_line VALUES (1, 1, 2, 9004, 4, 4, NULL, NULL), (2, 2, 2, 9004, 1, 2, NULL, NULL);
SELECT pg_temp.log('appointment_booking_line');
CREATE TABLE oom_enterprise.e_appointment_answer_input (id int, appointment_type_id int, calendar_event_id int, partner_id int, question_id int,
  value_answer_id int, value_text_box text);
INSERT INTO oom_enterprise.e_appointment_answer_input VALUES (1, 1, 9001, 9006, 1, NULL, 'The old one'), (2, 2, 9004, 9005, 2, 5, NULL),
  (3, 2, 9004, 9005, 2, 6, NULL), (4, 1, 9001, 9006, 1, 5, NULL), (5, 1, 9001, 9006, 88, NULL, 'Lost question');
SELECT pg_temp.log('appointment_answer_input');

INSERT INTO mail_message (id, model, res_id, message_type, body, date) VALUES (9001, 'oom:appointment.type', 1, 'comment', '<p>On the type</p>', '2025-01-05'),
  (9002, 'calendar.event', 9001, 'comment', '<p>On the meeting</p>', '2025-02-05');
CREATE TABLE oom_enterprise.test_before AS SELECT (SELECT max(id) FROM mail_mail) AS mail, (SELECT max(id) FROM mail_message) AS message,
  (SELECT md5(string_agg(e::text, '|' ORDER BY id)) FROM calendar_event e) AS events,
  (SELECT md5(string_agg(e::text, '|' ORDER BY id)) FROM calendar_attendee e) AS people;
SELECT setval(pg_get_serial_sequence(t, 'id'), 100000) FROM unnest(ARRAY['res_partner', 'res_users', 'calendar_event', 'calendar_alarm', 'mail_message', 'calendar_attendee', 'resource_resource']) t;
