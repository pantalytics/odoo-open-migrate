-- A small Enterprise Marketing Automation, as strip.sql leaves it. Every name is invented.
DO $$ BEGIN  -- required once Invoicing is installed
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'res_partner' AND column_name = 'autopost_bills') THEN
    ALTER TABLE res_partner ALTER autopost_bills SET DEFAULT 'ask';
  END IF;
END $$;
INSERT INTO res_partner (id, name, email, email_normalized, complete_name, active, type, is_company, commercial_partner_id)
SELECT i, 'Reader ' || i, 'reader' || i || '@mk.example.com', 'reader' || i || '@mk.example.com', 'Reader ' || i,
       true, 'contact', false, i FROM generate_series(9100, 9120) i
UNION ALL
SELECT i, 'Bulk ' || i, 'bulk' || i || '@bulk.example.com', 'bulk' || i || '@bulk.example.com', 'Bulk ' || i,
       true, 'contact', false, i FROM generate_series(20001, 25000) i;
INSERT INTO res_partner (id, name, email, complete_name, active, type, is_company, commercial_partner_id)
VALUES (9001, 'Rowan Marketer', 'rowan@mk-office.example.com', 'Rowan Marketer', true, 'contact', false, 9001);
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type)
VALUES (9001, 'rowan', 9001, 1, true, false, 'inbox');
INSERT INTO res_company_users_rel (cid, user_id) VALUES (1, 9001);
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, 9001 FROM ir_model_data d WHERE d.module = 'base' AND d.name IN ('group_user', 'group_partner_manager');
CREATE TABLE oom_enterprise.e_res_groups_users_rel (uid int, gid int, group_name text);
INSERT INTO oom_enterprise.e_res_groups_users_rel VALUES (9001, 61, 'marketing_automation.group_marketing_automation_user');
SELECT oom_enterprise.keep('res_groups_users_rel', 'pairs');

INSERT INTO utm_campaign (id, name, title, user_id, stage_id, is_auto_campaign, active)
SELECT i, 'c' || i, jsonb_build_object('en_US', t), u, (SELECT min(id) FROM utm_stage), false, true
  FROM (VALUES (701, 'Welcome', 9001), (702, 'Old news', 9001), (703, 'Unreadable', 1), (704, 'On a gone model', 9001),
               (705, 'Strange state', 9001), (706, 'Big', 9001)) v(i, t, u);
UPDATE utm_campaign SET ab_testing_schedule_datetime = '2020-01-01' WHERE id BETWEEN 701 AND 706;
INSERT INTO utm_tag (id, name, color) VALUES (801, '{"en_US": "Newcomers"}', 4);
INSERT INTO utm_tag_rel (tag_id, campaign_id) VALUES (701, 801);  -- Odoo has these two the wrong way round
INSERT INTO utm_source (id, name) SELECT i, 'Act ' || i FROM generate_series(601, 640) i;

-- The mailings stayed: they are Community's.
INSERT INTO mailing_mailing (id, source_id, subject, body_arch, body_html, email_from, mailing_model_id, mailing_type,
       mailing_domain, state, user_id, active, keep_archives, reply_to_mode, medium_id, campaign_id, schedule_type)
SELECT m.id, m.src, m.subject, m.body, m.body, 'news@mk.example.com',
       (SELECT id FROM ir_model WHERE model = 'res.partner'), 'mail', '[]', m.state, 9001, true, false, 'update',
       (SELECT min(id) FROM utm_medium), m.camp, 'now'
  FROM (VALUES (901, 601, 'Hello there', '<p>Design of 901 <a href="https://shop.example.com/a">Shop</a></p>', 'sending', 701),
               (902, 602, 'You opened', '<p>Design of 902</p>', 'done', 701),
               (903, 604, 'You clicked', '<p>Design of 903</p>', 'sending', 701),
               (904, 605, 'Shared by two', '<p>Design of 904</p>', 'sending', 701),
               (905, 630, 'Of no activity', '<p>Design of 905</p>', 'in_queue', 701),
               (906, 606, 'Big', '<p>Design of 906</p>', 'sending', 706),
               (910, 640, 'An ordinary newsletter', '<p>Design of 910</p>', 'done', NULL)) m(id, src, subject, body, state, camp);
CREATE TABLE oom_enterprise.e_mailing_mailing (id int, use_in_marketing_automation bool);
INSERT INTO oom_enterprise.e_mailing_mailing SELECT i, true FROM generate_series(901, 906) i;
SELECT oom_enterprise.keep('mailing_mailing', 'columns');
INSERT INTO ir_act_server (id, name, type, binding_type, model_id, state, usage, code)
SELECT 9500, '{"en_US": "Tag as reader"}', 'ir.actions.server', 'action', id, 'code', 'ir_actions_server',
       'record.write({''comment'': ''reader''})' FROM ir_model WHERE model = 'res.partner';

CREATE TABLE oom_enterprise.e_marketing_campaign (
  id int, utm_campaign_id int, model_id int, unique_field_id int, mailing_filter_id int, state text, model_name text,
  domain text, active bool, last_sync_date timestamp, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_marketing_campaign VALUES
 (1, 701, NULL, (SELECT id FROM ir_model_fields WHERE model = 'res.partner' AND name = 'email_normalized'), NULL, 'running',
  'res.partner', '[("email", "ilike", "@mk.example.com")]', true, '2026-01-05', 9001, '2026-01-01 08:00', 9001, '2026-01-02 08:00'),
 (2, 702, NULL, NULL, NULL, 'stopped', 'res.partner', '[("email", "ilike", "@mk.example.com")]', false, NULL, 2, '2025-01-01', 2, '2025-01-01'),
 (3, 703, NULL, 999999, NULL, 'draft', 'res.partner', '[("email", "=", nothing_here)]', true, NULL, 2, '2025-01-01', 2, '2025-01-01'),
 (4, 704, NULL, NULL, NULL, 'running', 'x.gone', '[]', true, NULL, 2, '2025-01-01', 2, '2025-01-01'),
 (5, 705, NULL, NULL, NULL, 'paused', 'res.partner', '[("no_such_field", "=", 1)]', true, NULL, 2, '2025-01-01', 2, '2025-01-01'),
 (6, 706, NULL, NULL, NULL, 'running', 'res.partner', '[("email", "ilike", "@bulk.example.com")]', true, NULL, 9001, '2025-01-01', 9001, '2025-01-01');
SELECT oom_enterprise.keep('marketing_campaign');

CREATE TABLE oom_enterprise.e_marketing_activity (
  id int, source_id int, mass_mailing_id int, server_action_id int, campaign_id int, interval_number int,
  interval_standardized int, validity_duration_number int, parent_id int, activity_type text,
  mass_mailing_id_mailing_type text, interval_type text, validity_duration_type text, domain text, activity_domain text,
  trigger_type text, validity_duration bool, require_sync bool, create_uid int, create_date timestamp, write_uid int,
  write_date timestamp);
INSERT INTO oom_enterprise.e_marketing_activity
SELECT id, src, mail, act, camp, n, 0, vn, parent, kind, 'mail', unit, vt, '[]', dom, trig, vn IS NOT NULL, false,
       2, '2026-01-01', 2, '2026-01-01'
  FROM (VALUES
   (14, 605, 904, NULL::int, 1, 5, 'days', NULL::int, NULL, 13, 'email', '[]', 'activity'),  -- before the ones it follows
   (11, 601, 901, NULL, 1, 0, 'hours', NULL, NULL, NULL, 'email', '[]', 'begin'),
   (12, 602, 902, NULL, 1, 1, 'days', NULL, NULL, 11, 'email', '[]', 'mail_open'),
   (13, 604, 903, NULL, 1, 1, 'hours', NULL, NULL, 12, 'email', '[]', 'mail_click'),
   (15, 603, NULL, 9500, 1, 3, 'days', 2, 'days', 11, 'action', '[("name", "!=", False)]', 'mail_not_open'),
   (16, 607, NULL, 9500, 1, 0, 'hours', NULL, NULL, 11, 'action', '[]', 'mail_bounce'),
   (17, 608, NULL, NULL, 1, 1, 'days', NULL, NULL, 11, 'whatsapp', '[]', 'activity'),
   (18, 609, 910, NULL, 1, 1, 'days', NULL, NULL, 17, 'email', '[]', 'activity'),
   (20, 614, NULL, NULL, 1, 1, 'days', NULL, NULL, 11, 'sms', '[]', 'activity'),  -- a place only with the app for texts
   (19, 610, NULL, 888888, 1, 1, 'days', NULL, NULL, 14, 'action', '[]', 'activity'),
   (21, 611, 904, NULL, 2, 0, 'hours', NULL, NULL, NULL, 'email', '[]', 'begin'),
   (61, 606, 906, NULL, 6, 0, 'hours', NULL, NULL, NULL, 'email', '[]', 'begin'),
   (62, 612, NULL, 9500, 6, 1, 'hours', NULL, NULL, 61, 'action', '[]', 'mail_open'),
   (63, 613, NULL, 9500, 6, 9, 'weeks', NULL, NULL, 61, 'action', '[]', 'mail_not_open'))
  v(id, src, mail, act, camp, n, unit, vn, vt, parent, kind, dom, trig);
SELECT oom_enterprise.keep('marketing_activity');

CREATE TABLE oom_enterprise.e_marketing_participant (
  id int, campaign_id int, model_id int, res_id int, model_name text, state text, is_test bool,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_marketing_participant
SELECT id, camp, NULL::int, res, 'res.partner', st, test, 1, timestamp '2026-01-01 09:00', 1, timestamp '2026-01-01 09:00' FROM (VALUES
  (101, 1, 9101, 'running', false), (102, 1, 9102, 'running', false), (103, 1, 9103, 'running', false),
  (104, 1, 9104, 'running', false), (105, 1, 99999, 'running', false), (106, 1, 9105, 'completed', false),
  (107, 1, 9101, 'running', false), (108, 1, 9106, 'running', true), (109, 1, 9107, 'running', false),
  (110, 1, 9108, 'running', false), (111, 1, 9109, 'unlinked', false), (112, 1, 9110, 'running', false),
  (113, 1, 9111, 'waiting', false), (114, 1, 9112, 'running', false),
  (115, 1, 9113, 'running', false), (116, 1, 9113, 'running', false),
  (201, 2, 9101, 'completed', false), (401, 4, 9101, 'running', false)) v(id, camp, res, st, test)
UNION ALL SELECT i, 6, NULL, i, 'res.partner', 'running', false, 1, timestamp '2026-01-01', 1, timestamp '2026-01-01' FROM generate_series(20001, 25000) i;
SELECT oom_enterprise.keep('marketing_participant');

CREATE TABLE oom_enterprise.e_marketing_trace (
  id int, participant_id int, res_id int, activity_id int, parent_id int, state text, state_msg text, is_test bool,
  schedule_date timestamp, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_marketing_trace
SELECT id, person, NULL::int, act, parent, st, msg, person = 108, at::timestamp, 1, timestamp '2026-01-01 09:00', 1, timestamp '2026-01-01 10:00' FROM (VALUES
  -- opened and clicked; the follow-up is due since long
  (1001, 101, 11, NULL::int, 'processed', NULL, '2026-01-01 09:00'),
  (1002, 101, 12, 1001, 'scheduled', NULL, '2026-01-02 09:30'),
  (1003, 101, 15, 1001, 'canceled', 'Parent activity mail opened', '2026-01-04 09:00'),
  -- waits for the mail to be opened
  (1011, 102, 11, NULL, 'processed', NULL, '2026-01-01 09:00'),
  (1012, 102, 12, 1011, 'scheduled', NULL, NULL),
  (1013, 102, 15, 1011, 'rejected', 'Rejected by activity filter or record deleted / archived', '2026-01-04 09:00'),
  -- bounced
  (1021, 103, 11, NULL, 'processed', NULL, '2026-01-01 09:00'),
  (1022, 103, 12, 1021, 'canceled', NULL, NULL),
  (1023, 103, 16, 1021, 'processed', NULL, '2026-01-01 09:20'),
  -- failed
  (1031, 104, 11, NULL, 'error', 'Exception in mass mailing: no address', '2026-01-01 09:00'),
  -- the record is gone
  (1041, 105, 11, NULL, 'scheduled', NULL, '2026-01-01 09:00'),
  -- went the whole way, with a planned one left behind
  (1051, 106, 11, NULL, 'processed', NULL, '2026-01-01 09:00'),
  (1052, 106, 12, 1051, 'processed', NULL, '2026-01-02 09:00'),
  (1053, 106, 13, 1052, 'processed', NULL, '2026-01-02 11:00'),
  (1054, 106, 14, 1053, 'processed', NULL, '2026-01-07 11:00'),
  (1055, 106, 15, 1051, 'scheduled', NULL, '2026-01-04 09:00'),
  -- 9101 a second time, never mailed as this one
  (1061, 107, 11, NULL, 'scheduled', NULL, '2026-01-01 09:00'),
  -- a test
  (1071, 108, 11, NULL, 'processed', NULL, '2026-01-01 09:00'),
  (1072, 108, 12, 1071, 'scheduled', NULL, '2026-01-02 09:00'),
  -- the mail went and the server stopped before it was written down
  (1081, 109, 11, NULL, 'scheduled', NULL, '2026-01-01 09:00'),
  -- never had anything: this one has to get the mail
  (1091, 110, 11, NULL, 'scheduled', NULL, '2026-01-01 09:00'),
  -- an unknown state, an unknown state of a participant, and an activity without a place
  (1101, 112, 11, NULL, 'paused', NULL, '2026-01-01 09:00'),
  (1111, 113, 11, NULL, 'scheduled', NULL, '2026-01-01 09:00'),
  (1121, 114, 11, NULL, 'processed', NULL, '2026-01-01 09:00'),
  (1122, 114, 17, 1121, 'scheduled', NULL, '2026-01-02 09:00'),
  (1123, 114, 15, 1121, 'scheduled', NULL, '2026-01-04 09:00'),
  (1124, 114, 15, 1121, 'scheduled', NULL, '2026-01-04 09:00'),
  (1125, 114, 777, 1121, 'processed', NULL, '2026-01-02 09:00'),
  -- 9113 is in twice as well: what the other one had is not done again
  (1131, 115, 11, NULL, 'processed', NULL, '2026-01-01 09:00'),
  (1132, 115, 12, 1131, 'processed', NULL, '2026-01-02 09:00'),
  (1133, 115, 15, 1131, 'scheduled', NULL, '2026-01-04 09:00'),
  (1141, 116, 15, NULL, 'processed', NULL, '2026-01-04 09:00'),
  -- the other campaign with the same mail
  (2001, 201, 21, NULL, 'processed', NULL, '2025-02-01 09:00'),
  (4001, 401, 41, NULL, 'scheduled', NULL, '2025-02-01 09:00')) v(id, person, act, parent, st, msg, at)
UNION ALL
SELECT 100000 + i * 3 + k, i, NULL, 61 + k, CASE WHEN k > 0 THEN 100000 + i * 3 END,
       CASE WHEN k = 0 THEN 'processed' WHEN k = 1 AND i % 2 = 0 THEN 'processed' WHEN k = 2 AND i % 2 = 0 THEN 'canceled' ELSE 'scheduled' END, NULL, false,
       CASE k WHEN 0 THEN '2026-01-01'::timestamp WHEN 2 THEN '2099-01-01' END, 1, timestamp '2026-01-01', 1, timestamp '2026-01-01'
  FROM generate_series(20001, 25000) i, generate_series(0, 2) k;
SELECT oom_enterprise.keep('marketing_trace');

-- What happened to each mail is Community's too.
INSERT INTO mailing_trace (id, trace_type, model, res_id, email, mass_mailing_id, campaign_id, trace_status,
       sent_datetime, open_datetime, links_click_datetime, reply_datetime)
SELECT id, 'mail', 'res.partner', res, 'reader' || res || '@mk.example.com', mail, 701, st, sent::timestamp, op::timestamp, cl::timestamp, NULL::timestamp
  FROM (VALUES
  (5001, 9101, 901, 'open', '2026-01-01 09:01', '2026-01-01 09:30', '2026-01-01 09:31'),
  (5011, 9102, 901, 'sent', '2026-01-01 09:01', NULL, NULL), (5021, 9103, 901, 'bounce', '2026-01-01 09:01', NULL, NULL),
  (5031, 9104, 901, 'error', NULL, NULL, NULL), (5051, 9105, 901, 'open', '2026-01-01 09:01', '2026-01-01 10:00', NULL),
  (5052, 9105, 902, 'open', '2026-01-02 09:01', '2026-01-02 10:00', '2026-01-02 10:00'), (5053, 9105, 903, 'sent', '2026-01-02 11:01', NULL, NULL),
  (5054, 9105, 904, 'sent', '2026-01-07 11:01', NULL, NULL), (5071, 9106, 901, 'sent', '2026-01-01 09:01', NULL, NULL),
  (5081, 9107, 901, 'sent', '2026-01-01 09:01', NULL, NULL), (5121, 9112, 901, 'sent', '2026-01-01 09:01', NULL, NULL),
  (5201, 9101, 904, 'open', '2025-02-01 09:01', '2025-02-01 10:00', '2025-02-01 10:00')) v(id, res, mail, st, sent, op, cl)
UNION ALL
SELECT 100000 + i, 'mail', 'res.partner', i, 'bulk' || i || '@bulk.example.com', 906, 706,
       CASE WHEN i % 2 = 0 THEN 'open' ELSE 'sent' END, timestamp '2026-01-01', CASE WHEN i % 2 = 0 THEN '2026-01-02'::timestamp END, NULL::timestamp, NULL::timestamp
  FROM generate_series(20001, 25000) i;
CREATE TABLE oom_enterprise.e_mailing_trace (id int, marketing_trace_id int);
INSERT INTO oom_enterprise.e_mailing_trace VALUES (5001, 1001), (5011, 1011), (5021, 1021), (5031, 1031), (5051, 1051),
 (5052, 1052), (5053, 1053), (5054, 1054), (5071, 1071), (5081, 1081), (5121, 1121), (5201, 2001);
INSERT INTO oom_enterprise.e_mailing_trace SELECT 100000 + i, 100000 + i * 3 FROM generate_series(20001, 25000) i;
SELECT oom_enterprise.keep('mailing_trace', 'columns');
INSERT INTO link_tracker (id, url, mass_mailing_id, campaign_id) VALUES (4001, 'https://shop.example.com/a', 901, 701), (4002, 'https://shop.example.com/b', 904, 701);
INSERT INTO link_tracker_code (id, code, link_id) VALUES (4001, 'mkA', 4001), (4002, 'mkB', 4002);
INSERT INTO link_tracker_click (id, link_id, campaign_id, mass_mailing_id, mailing_trace_id) VALUES (4101, 4001, 701, 901, 5001), (4102, 4002, 701, 904, 5201);

CREATE TABLE oom_enterprise.e_marketing_campaign_test (id int, campaign_id int, res_id int);
INSERT INTO oom_enterprise.e_marketing_campaign_test VALUES (1, 1, 9106);
SELECT oom_enterprise.keep('marketing_campaign_test');
INSERT INTO mail_message (id, model, res_id, message_type, body, date) VALUES
 (9900001, 'oom:marketing.campaign', 1, 'comment', '<p>Said on the campaign</p>', '2026-01-02'),
 (9900002, 'oom:marketing.participant', 101, 'comment', '<p>Said on the participant</p>', '2026-01-02');
