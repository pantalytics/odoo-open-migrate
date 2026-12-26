-- Text messages in a campaign, as strip.sql leaves it. Every name and number is invented.
DO $$ BEGIN  -- required once Invoicing is installed
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'res_partner' AND column_name = 'autopost_bills') THEN
    ALTER TABLE res_partner ALTER autopost_bills SET DEFAULT 'ask';
  END IF;
END $$;
INSERT INTO res_partner (id, name, phone, phone_sanitized, complete_name, active, type, is_company, commercial_partner_id, country_id)
SELECT i, 'Texter ' || i, '+3247000' || i, '+3247000' || i, 'Texter ' || i, true, 'contact', false, i,
       (SELECT id FROM res_country WHERE code = 'BE') FROM generate_series(9201, 9205) i;
INSERT INTO utm_campaign (id, name, title, user_id, stage_id, is_auto_campaign, active)
VALUES (701, 'Texts', '{"en_US": "Texts"}', 2, (SELECT min(id) FROM utm_stage), false, true);
INSERT INTO utm_source (id, name) SELECT i, 'Text ' || i FROM generate_series(601, 604) i;
INSERT INTO mailing_mailing (id, source_id, subject, body_plaintext, email_from, mailing_model_id, mailing_type,
       mailing_domain, state, user_id, active, keep_archives, reply_to_mode, medium_id, campaign_id, schedule_type)
SELECT m.id, m.src, m.subject, m.body, 'news@mk.example.com', (SELECT id FROM ir_model WHERE model = 'res.partner'), 'sms',
       '[]', 'sending', 2, true, false, 'update', (SELECT min(id) FROM utm_medium), 701, 'now'
  FROM (VALUES (901, 601, 'First text', 'Hello there'), (902, 602, 'Second text', 'You clicked')) m(id, src, subject, body);
CREATE TABLE oom_enterprise.e_mailing_mailing (id int, use_in_marketing_automation bool);
INSERT INTO oom_enterprise.e_mailing_mailing VALUES (901, true), (902, true);
SELECT oom_enterprise.keep('mailing_mailing', 'columns');
INSERT INTO ir_act_server (id, name, type, binding_type, model_id, state, usage, code)
SELECT 9500, '{"en_US": "Note it"}', 'ir.actions.server', 'action', id, 'code', 'ir_actions_server',
       'record.write({''comment'': ''texted''})' FROM ir_model WHERE model = 'res.partner';
CREATE TABLE oom_enterprise.e_marketing_campaign (id int, utm_campaign_id int, unique_field_id int, state text, model_name text, domain text, active bool);
INSERT INTO oom_enterprise.e_marketing_campaign VALUES (1, 701, NULL, 'running', 'res.partner', '[("name", "ilike", "Texter")]', true);
SELECT oom_enterprise.keep('marketing_campaign');
CREATE TABLE oom_enterprise.e_marketing_activity (
  id int, source_id int, mass_mailing_id int, server_action_id int, campaign_id int, interval_number int, parent_id int,
  activity_type text, interval_type text, activity_domain text, trigger_type text);
INSERT INTO oom_enterprise.e_marketing_activity VALUES
 (11, 601, 901, NULL, 1, 0, NULL, 'sms', 'hours', '[]', 'begin'),
 (12, 602, 902, NULL, 1, 1, 11, 'sms', 'hours', '[]', 'sms_click'),
 (13, 603, NULL, 9500, 1, 2, 11, 'action', 'days', '[]', 'sms_not_click'),
 (14, 604, NULL, 9500, 1, 0, 11, 'action', 'hours', '[]', 'sms_bounce');
SELECT oom_enterprise.keep('marketing_activity');
CREATE TABLE oom_enterprise.e_marketing_participant (id int, campaign_id int, res_id int, model_name text, state text, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_marketing_participant
SELECT 100 + i, 1, 9200 + i, 'res.partner', 'running', 2, '2026-01-01', 2, '2026-01-01' FROM generate_series(1, 4) i;
SELECT oom_enterprise.keep('marketing_participant');
CREATE TABLE oom_enterprise.e_marketing_trace (id int, participant_id int, activity_id int, parent_id int, state text, schedule_date timestamp, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_marketing_trace
SELECT id, person, act, parent, st, at::timestamp, 1, timestamp '2026-01-01 09:00', 1, timestamp '2026-01-01 10:00' FROM (VALUES
  (1001, 101, 11, NULL::int, 'processed', '2026-01-01 09:00'), (1002, 101, 12, 1001, 'scheduled', '2026-01-01 11:00'),
  (1011, 102, 11, NULL, 'processed', '2026-01-01 09:00'), (1012, 102, 12, 1011, 'scheduled', NULL),
  (1021, 103, 11, NULL, 'processed', '2026-01-01 09:00'), (1024, 103, 14, 1021, 'processed', '2026-01-01 09:10'),
  (1031, 104, 11, NULL, 'scheduled', '2026-01-01 09:00')) v(id, person, act, parent, st, at);
SELECT oom_enterprise.keep('marketing_trace');
INSERT INTO mailing_trace (id, trace_type, model, res_id, sms_number, mass_mailing_id, campaign_id, trace_status, sent_datetime, links_click_datetime)
VALUES (5001, 'sms', 'res.partner', 9201, '+32470009201', 901, 701, 'open', '2026-01-01 09:01', '2026-01-01 10:00'),
       (5011, 'sms', 'res.partner', 9202, '+32470009202', 901, 701, 'sent', '2026-01-01 09:01', NULL),
       (5021, 'sms', 'res.partner', 9203, '+32470009203', 901, 701, 'bounce', '2026-01-01 09:01', NULL);
CREATE TABLE oom_enterprise.e_mailing_trace (id int, marketing_trace_id int);
INSERT INTO oom_enterprise.e_mailing_trace VALUES (5001, 1001), (5011, 1011), (5021, 1021);
SELECT oom_enterprise.keep('mailing_trace', 'columns');
