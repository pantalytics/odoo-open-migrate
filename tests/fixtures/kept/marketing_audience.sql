-- Who gets into a campaign: one campaign per kind of filter, on seven contacts. Every name is invented.
DO $$ BEGIN  -- required once Invoicing is installed
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'res_partner' AND column_name = 'autopost_bills') THEN
    ALTER TABLE res_partner ALTER autopost_bills SET DEFAULT 'ask';
  END IF;
END $$;
INSERT INTO res_partner (id, name, email, complete_name, active, type, is_company, commercial_partner_id)
VALUES (9001, 'Rowan Marketer', 'rowan@mk-office.example.com', 'Rowan Marketer', true, 'contact', false, 9001),
       (9101, 'Seen', 'seen@mk.example.com', 'Seen', true, 'contact', false, 9101),
       (9102, 'Hidden', 'hidden@mk.example.com', 'Hidden', true, 'contact', false, 9102);
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type)
VALUES (9001, 'rowan', 9001, 1, true, false, 'inbox');
INSERT INTO res_company_users_rel (cid, user_id) VALUES (1, 9001);
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, 9001 FROM ir_model_data d WHERE d.module = 'base' AND d.name IN ('group_user', 'group_partner_manager');
CREATE TABLE oom_enterprise.e_res_groups_users_rel (uid int, gid int, group_name text);
INSERT INTO oom_enterprise.e_res_groups_users_rel VALUES (9001, 61, 'marketing_automation.group_marketing_automation_user');
SELECT oom_enterprise.keep('res_groups_users_rel', 'pairs');
-- The responsible may not see one of the two partners; the job of the old Odoo saw both.
INSERT INTO ir_rule (name, model_id, domain_force, active, "global", perm_read, perm_write, perm_create, perm_unlink)
SELECT 'Not that one', id, '[("name", "!=", "Hidden")]', true, true, true, true, true, true FROM ir_model WHERE model = 'res.partner';

DELETE FROM mailing_subscription;
DELETE FROM mailing_contact;
INSERT INTO mailing_list (id, name, active) VALUES (51, 'Readers', true), (52, 'Friends', true), (53, 'On the mail', true);
INSERT INTO mailing_contact (id, name, email, email_normalized, company_name, create_uid)
SELECT i, 'Contact ' || i, 'c' || i || '@mk.example.com', 'c' || i || '@mk.example.com',
       CASE WHEN i = 9205 THEN 'Bakery' END, CASE WHEN i IN (9203, 9205) THEN 9001 ELSE 1 END FROM generate_series(9201, 9207) i;
INSERT INTO mailing_subscription (contact_id, list_id, opt_out)
VALUES (9201, 51, false), (9202, 51, true), (9203, 52, false), (9204, 52, true), (9206, 51, false), (9206, 52, true), (9207, 53, false);

INSERT INTO utm_campaign (id, name, title, user_id, stage_id, is_auto_campaign, active)
SELECT i, 'c' || i, jsonb_build_object('en_US', 'Audience ' || i), 9001, (SELECT min(id) FROM utm_stage), false, true FROM generate_series(701, 716) i;
INSERT INTO utm_source (id, name) SELECT i, 'Act ' || i FROM generate_series(601, 616) i;
INSERT INTO mailing_mailing (id, source_id, subject, body_arch, body_html, email_from, mailing_model_id, mailing_type,
       mailing_domain, state, user_id, active, keep_archives, reply_to_mode, medium_id, campaign_id, schedule_type)
SELECT 900 + i, 600 + i, 'Mail ' || i, '<p>Hello</p>', '<p>Hello</p>', 'news@mk.example.com',
       (SELECT id FROM ir_model WHERE model = 'mailing.contact'), 'mail', '[]', 'sending', 9001, true, false, 'update',
       (SELECT min(id) FROM utm_medium), 700 + i, 'now' FROM generate_series(1, 15) i;
INSERT INTO mail_mass_mailing_list_rel (mailing_mailing_id, mailing_list_id) VALUES (902, 51), (908, 52), (909, 53);
CREATE TABLE oom_enterprise.e_mailing_mailing (id int, use_in_marketing_automation bool);
INSERT INTO oom_enterprise.e_mailing_mailing SELECT i, true FROM generate_series(901, 915) i;
SELECT oom_enterprise.keep('mailing_mailing', 'columns');
INSERT INTO ir_act_server (id, name, type, binding_type, model_id, state, usage, code)
SELECT 9500, '{"en_US": "Nothing"}', 'ir.actions.server', 'action', id, 'code', 'ir_actions_server', 'pass'
  FROM ir_model WHERE model = 'res.partner';

CREATE TABLE oom_enterprise.e_marketing_campaign (id int, utm_campaign_id int, mailing_filter_id int, state text, model_name text, domain text, active bool);
INSERT INTO oom_enterprise.e_marketing_campaign
SELECT id, 700 + id, saved, 'running', model, dom, true FROM (VALUES
  (1, NULL::int, 'mailing.contact', '[]'),
  (2, NULL, 'mailing.contact', '[("list_ids", "in", [51])]'),
  (3, NULL, 'mailing.contact', '["|", ("list_ids", "in", [51]), ("list_ids", "in", [52])]'),
  (4, NULL, 'mailing.contact', '["|", ("list_ids", "in", [51]), ("company_name", "=", "Bakery")]'),
  (5, NULL, 'mailing.contact', '[("create_uid", "=", user.id)]'),
  (6, NULL, 'mailing.contact', '[("email", "=", nothing_here)]'),
  (7, NULL, 'mailing.contact', '[("subscription_ids", "any", [("list_id", "in", [51]), ("opt_out", "=", False)])]'),
  (8, NULL, 'mailing.contact', NULL),  -- its mail names a list
  (9, NULL, 'mailing.contact', '[("list_ids", "in", [51]), ("email", "ilike", "c920")]'),  -- its mail names another list
  (10, NULL, 'mailing.contact', '[("list_ids", "in", [ref("mass_mailing.mailing_list_data")])]'),
  (11, NULL, 'mailing.contact', '[("email", "=", user.partner_id.email)]'),
  (12, 999999, 'mailing.contact', NULL),  -- its favorite filter is gone
  (13, NULL, 'mailing.contact', '[("no_such_field", "=", 1)]'),
  (14, NULL, 'mailing.contact', '["!", ("list_ids", "in", [51])]'),
  (15, NULL, 'mailing.contact', '[("subscription_ids", "any", [("list_id", "in", [51]), ("opt_out", "=", True)])]'),
  (16, NULL, 'res.partner', '[("email", "ilike", "@mk.example.com")]')) v(id, saved, model, dom);
SELECT oom_enterprise.keep('marketing_campaign');
CREATE TABLE oom_enterprise.e_marketing_activity (
  id int, source_id int, mass_mailing_id int, server_action_id int, campaign_id int, interval_number int, parent_id int,
  activity_type text, interval_type text, activity_domain text, trigger_type text);
INSERT INTO oom_enterprise.e_marketing_activity
SELECT i, 600 + i, 900 + i, NULL::int, i, 0, NULL::int, 'email', 'hours', '[]', 'begin' FROM generate_series(1, 15) i
UNION ALL SELECT 16, 616, NULL, 9500, 16, 0, NULL, 'action', 'hours', '[("create_uid", "!=", user.id)]', 'begin';
SELECT oom_enterprise.keep('marketing_activity');
