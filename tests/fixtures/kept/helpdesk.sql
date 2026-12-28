-- A small Enterprise helpdesk, as strip.sql leaves it. Every name is invented.
DO $$ BEGIN  -- required once Invoicing is installed
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'res_partner' AND column_name = 'autopost_bills') THEN
    ALTER TABLE res_partner ALTER autopost_bills SET DEFAULT 'ask';
  END IF;
END $$;
ALTER TABLE sale_order ALTER picking_policy SET DEFAULT 'direct';
INSERT INTO res_partner (id, name, email, phone, company_id, active, type, is_company, commercial_partner_id)
VALUES (9001, 'Rowan Agent', 'rowan@helpdesk.example.com', NULL, NULL, true, 'contact', false, 9001),
       (9002, 'Sky Agent', 'sky@helpdesk.example.com', NULL, NULL, true, 'contact', false, 9002),
       (9010, 'Windmill Bakery', 'office@windmill.example.com', '+31 10 000 0001', NULL, true, 'contact', true, 9010),
       (9011, 'Kim Baker', 'kim@windmill.example.com', '+31 10 000 0002', NULL, true, 'contact', false, 9010);
UPDATE res_partner SET parent_id = 9010 WHERE id = 9011;
UPDATE res_partner SET complete_name = name, email_normalized = email WHERE id BETWEEN 9001 AND 9011;
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type)
VALUES (9001, 'rowan', 9001, 1, true, false, 'inbox'), (9002, 'sky', 9002, 1, true, false, 'email'),
       (9011, 'kim', 9011, 1, true, true, 'email');
INSERT INTO res_company_users_rel (cid, user_id) VALUES (1, 9001), (1, 9002), (1, 9011);
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, u.id FROM ir_model_data d, res_users u
 WHERE d.module = 'base' AND (d.name = 'group_user' AND u.id IN (9001, 9002) OR d.name = 'group_portal' AND u.id = 9011);

CREATE TABLE oom_enterprise.e_helpdesk_team (
  id int, name jsonb, description jsonb, active bool, company_id int, sequence int, color int,
  auto_assignment bool, assign_method text, privacy_visibility text, use_alias bool, alias_id int,
  use_sla bool, use_rating bool, use_website_helpdesk_form bool, allow_portal_ticket_closing bool,
  auto_close_ticket bool, auto_close_day int, to_stage_id int, resource_calendar_id int,
  use_helpdesk_timesheet bool, project_id int, use_coupons bool, ticket_properties jsonb,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_helpdesk_team VALUES
 (1, '{"en_US": "Customer Care", "nl_NL": "Klantenservice"}', '{"en_US": "<p>We answer.</p>"}', true, 1, 1, 3,
  true, 'randomly', 'portal', true, 501, true, true, true, true, false, 0, NULL, 1, true, NULL, false,
  '[{"name": "a1b2c3d4e5f60718", "type": "char", "string": "Serial number"}]',
  2, '2023-01-02 08:00:00', 9001, '2024-01-02 08:00:00'),
 (2, '{"en_US": "Repairs"}', NULL, true, 1, 2, 0,
  true, 'tags', 'invited_internal', true, 502, true, false, false, false, true, 10, 14, 1, false, NULL, true, NULL,
  2, '2023-01-03 08:00:00', 2, '2023-01-03 08:00:00');
ALTER TABLE oom_enterprise.e_helpdesk_team ADD is_published bool DEFAULT true, ADD website_id int;
UPDATE oom_enterprise.e_helpdesk_team SET use_website_helpdesk_form = true;  -- also the one for colleagues
SELECT oom_enterprise.keep('helpdesk_team');
CREATE TABLE oom_enterprise.e_helpdesk_team_res_users_rel (helpdesk_team_id int, res_users_id int);
INSERT INTO oom_enterprise.e_helpdesk_team_res_users_rel VALUES (1, 9001), (1, 9002), (1, 7777), (2, 9002);
SELECT oom_enterprise.keep('helpdesk_team_res_users_rel', 'pairs');
CREATE TABLE oom_enterprise.e_res_groups_users_rel (uid int, gid int, group_name text);
INSERT INTO oom_enterprise.e_res_groups_users_rel VALUES (9001, 61, 'helpdesk.group_helpdesk_user'),
 (9002, 61, 'helpdesk.group_helpdesk_user'), (9002, 62, 'helpdesk.group_helpdesk_manager'),
 (7777, 62, 'helpdesk.group_helpdesk_manager'), (9001, 63, 'helpdesk.group_use_sla');
SELECT oom_enterprise.keep('res_groups_users_rel', 'pairs');
-- The rows of Community's own tables that Enterprise's models took down with them.
CREATE TABLE oom_enterprise.e_mail_alias (id int, alias_name text, alias_contact text, alias_domain_id int);
INSERT INTO oom_enterprise.e_mail_alias VALUES (501, 'support', 'everyone', NULL), (502, 'repairs', 'partners', NULL);
SELECT oom_enterprise.keep('mail_alias', 'rows');

CREATE TABLE oom_enterprise.e_helpdesk_stage (
  id int, name jsonb, description text, sequence int, fold bool, active bool, template_id int,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_helpdesk_stage VALUES
 (11, '{"en_US": "New", "nl_NL": "Nieuw"}', NULL, 0, false, true, 900, 2, '2023-01-02 08:00:00', 2, '2023-01-02 08:00:00'),
 (12, '{"en_US": "In Progress"}', NULL, 1, false, true, NULL, 2, '2023-01-02 08:00:00', 2, '2023-01-02 08:00:00'),
 (13, '{"en_US": "On Hold"}', NULL, 1, false, true, NULL, 2, '2023-01-02 08:00:00', 2, '2023-01-02 08:00:00'),
 (14, '{"en_US": "Solved"}', NULL, 3, true, true, 901, 2, '2023-01-02 08:00:00', 2, '2023-01-02 08:00:00'),
 (15, '{"en_US": "Cancelled"}', NULL, 4, true, true, NULL, 2, '2023-01-02 08:00:00', 2, '2023-01-02 08:00:00'),
 (16, '{"en_US": "Nobody uses it"}', NULL, 2, false, true, NULL, 2, '2023-01-02 08:00:00', 2, '2023-01-02 08:00:00'),
 (17, '{"en_US": "Taken off the team"}', NULL, 9, false, true, 902, 2, '2023-01-02 08:00:00', 2, '2023-01-02 08:00:00');
SELECT oom_enterprise.keep('helpdesk_stage');
-- 900 works here as it is; 901 calls something that is not here; 902 is for a colleague.
CREATE TABLE oom_enterprise.e_mail_template (
  id int, name jsonb, subject jsonb, body_html jsonb, email_from text, partner_to text, lang text, auto_delete bool,
  email_to text, use_default_to bool);
INSERT INTO oom_enterprise.e_mail_template VALUES
 (900, '{"en_US": "Ticket: Received"}', '{"en_US": "We have it: {{ object.ticket_ref }}"}',
  '{"en_US": "<p>Our words for <t t-out=\"object.ticket_ref\">1</t>.</p>"}', '{{ (object.team_id.alias_email_from or object.company_id.email_formatted or user.email_formatted) }}', '{{ object.partner_id.id or '''' }}', '{{ object.partner_id.lang }}', true, NULL, true),
 (901, '{"en_US": "Ticket: Solved"}', '{"en_US": "Solved"}', '{"en_US": "<p t-out=\"object.not_here\"/>"}', NULL, NULL, NULL, true, NULL, false),
 (902, '{"en_US": "To the shop"}', '{"en_US": "Shop"}', '{"en_US": "<p>Have a look.</p>"}', NULL, NULL, NULL, true, 'shop@helpdesk.example.com', false);
SELECT oom_enterprise.keep('mail_template', 'rows');
INSERT INTO ir_attachment (id, name, res_model, res_id, type, url, company_id)
VALUES (9900003, 'map.txt', 'mail.template', 902, 'url', 'https://files.example.com/map.txt', 1),
       (9900004, 'terms.txt', 'mail.template', 902, 'url', 'https://files.example.com/terms.txt', 1);
-- Two templates send the terms; the file itself is of the second.
CREATE TABLE oom_enterprise.e_email_template_attachment_rel (email_template_id int, attachment_id int);
INSERT INTO oom_enterprise.e_email_template_attachment_rel VALUES (900, 9900004), (902, 9900003), (902, 9900004);
SELECT oom_enterprise.keep('email_template_attachment_rel', 'pairs');
CREATE TABLE oom_enterprise.e_team_stage_rel (helpdesk_team_id int, helpdesk_stage_id int);
INSERT INTO oom_enterprise.e_team_stage_rel VALUES (1,11),(1,12),(1,13),(1,14),(1,15),(2,11),(2,12),(2,14);
SELECT oom_enterprise.keep('team_stage_rel', 'pairs');
CREATE TABLE oom_enterprise.e_team_stage_auto_close_from_rel (helpdesk_team_id int, helpdesk_stage_id int);
INSERT INTO oom_enterprise.e_team_stage_auto_close_from_rel VALUES (2, 12);
SELECT oom_enterprise.keep('team_stage_auto_close_from_rel', 'pairs');

CREATE TABLE oom_enterprise.e_helpdesk_tag (id int, name jsonb, color int, create_uid int, create_date timestamp);
INSERT INTO oom_enterprise.e_helpdesk_tag VALUES
 (21, '{"en_US": "Oven"}', 4, 2, '2023-01-02 08:00:00'), (22, '{"en_US": "Invoice"}', 5, 2, '2023-01-02 08:00:00');
SELECT oom_enterprise.keep('helpdesk_tag');
CREATE TABLE oom_enterprise.e_helpdesk_ticket_type (id int, name jsonb, sequence int);
INSERT INTO oom_enterprise.e_helpdesk_ticket_type VALUES (31, '{"en_US": "Question"}', 1);
SELECT oom_enterprise.keep('helpdesk_ticket_type');

CREATE TABLE oom_enterprise.e_helpdesk_sla (
  id int, name text, description text, active bool, team_id int, stage_id int, priority text,
  company_id int, time float, create_uid int, create_date timestamp);
INSERT INTO oom_enterprise.e_helpdesk_sla VALUES
 (41, 'Answer in 90 minutes', '<p>Working time.</p>', true, 1, 12, '1', 1, 1.5, 2, '2023-02-01 08:00:00'),
 (42, 'Solve in two days', NULL, true, 1, 14, '1', 1, 16, 2, '2023-02-01 08:00:00'),
 (43, 'Old policy', NULL, false, 1, 14, '3', 1, 4, 2, '2023-02-01 08:00:00');
SELECT oom_enterprise.keep('helpdesk_sla');
CREATE TABLE oom_enterprise.e_helpdesk_sla_helpdesk_stage_rel (helpdesk_sla_id int, helpdesk_stage_id int);
INSERT INTO oom_enterprise.e_helpdesk_sla_helpdesk_stage_rel VALUES (42, 13);
SELECT oom_enterprise.keep('helpdesk_sla_helpdesk_stage_rel', 'pairs');
CREATE TABLE oom_enterprise.e_helpdesk_sla_helpdesk_tag_rel (helpdesk_sla_id int, helpdesk_tag_id int);
INSERT INTO oom_enterprise.e_helpdesk_sla_helpdesk_tag_rel VALUES (43, 21);
SELECT oom_enterprise.keep('helpdesk_sla_helpdesk_tag_rel', 'pairs');
CREATE TABLE oom_enterprise.e_helpdesk_sla_res_partner_rel (helpdesk_sla_id int, res_partner_id int);
INSERT INTO oom_enterprise.e_helpdesk_sla_res_partner_rel VALUES (43, 9010), (43, 8888);
SELECT oom_enterprise.keep('helpdesk_sla_res_partner_rel', 'pairs');

CREATE TABLE oom_enterprise.e_helpdesk_ticket (
  id int, ticket_ref text, name text, description text, team_id int, stage_id int, ticket_type_id int, user_id int,
  partner_id int, partner_name text, partner_email text, partner_phone text, partner_company_name text,
  company_id int, priority text, kanban_state text, color int, active bool, access_token text, email_cc text,
  assign_date timestamp, close_date timestamp, date_last_stage_update timestamp, close_hours float,
  medium_id int, sale_order_id int, properties jsonb, x_studio_floor text,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_helpdesk_ticket VALUES
 (101, '00101', 'Oven stays cold', '<p>It does not heat.</p>', 1, 12, 31, 9001, 9011, 'Kim Baker', 'kim@windmill.example.com',
  '+31 10 000 0002', NULL, 1, '1', 'blocked', 2, true, 'token-101', 'boss@windmill.example.com', now() - interval '1 day', NULL,
  now() - interval '20 hours', NULL, NULL, 6001, '{"a1b2c3d4e5f60718": "SN-0001"}', 'Second',
  9001, now() - interval '30 hours', 9001, now() - interval '1 hour'),
 (102, '00102', 'Copy of an invoice', NULL, 1, 14, NULL, 9002, 9010, 'Windmill Bakery', 'office@windmill.example.com',
  NULL, NULL, 1, '0', 'normal', 0, true, NULL, NULL, '2024-03-01 09:00:00', '2024-03-04 10:00:00', '2024-03-04 10:00:00', 12,
  NULL, NULL, NULL, NULL, 9002, '2024-03-01 08:30:00', 9002, '2024-03-04 10:00:00'),
 (103, '00104', 'The customer is gone', '<p>Old.</p>', 1, 13, NULL, 7777, 8888, 'Jo Gone', 'jo@gone.example.com',
  NULL, 'Gone Ltd', 1, '1', 'normal', 0, true, NULL, NULL, NULL, NULL, now() - interval '2 days', NULL,
  NULL, NULL, NULL, NULL, 7777, now() - interval '9 days', NULL, now() - interval '2 days'),
 (104, '00103', 'Put away', '<p>Archived.</p>', NULL, NULL, NULL, NULL, 9010, 'Windmill Bakery', NULL,
  NULL, NULL, 1, NULL, 'done', 0, false, NULL, NULL, NULL, NULL, NULL, NULL,
  NULL, NULL, NULL, NULL, 2, '2023-05-01 08:30:00', 2, '2023-05-01 08:30:00'),
 -- Of the team only colleagues saw, in a stage no team has.
 (105, '00099', 'Not for the customer', '<p>Between us.</p>', 2, 17, NULL, NULL, 9011, 'Kim Baker', 'kim@windmill.example.com',
  NULL, NULL, 1, '0', 'normal', 0, true, NULL, NULL, NULL, NULL, '2023-04-01 08:30:00', NULL,
  NULL, NULL, NULL, NULL, 2, '2023-04-01 08:30:00', 2, '2023-04-01 08:30:00');
UPDATE oom_enterprise.e_helpdesk_ticket SET medium_id =
  (SELECT res_id FROM ir_model_data WHERE module = 'utm' AND name = 'utm_medium_email') WHERE id = 101;
SELECT oom_enterprise.keep('helpdesk_ticket');
CREATE TABLE oom_enterprise.e_helpdesk_tag_helpdesk_ticket_rel (helpdesk_ticket_id int, helpdesk_tag_id int);
INSERT INTO oom_enterprise.e_helpdesk_tag_helpdesk_ticket_rel VALUES (101, 21), (102, 22), (102, 21);
SELECT oom_enterprise.keep('helpdesk_tag_helpdesk_ticket_rel', 'pairs');

CREATE TABLE oom_enterprise.e_helpdesk_sla_status (
  id int, ticket_id int, sla_id int, sla_stage_id int, deadline timestamp, reached_datetime timestamp,
  exceeded_hours float, create_date timestamp);
INSERT INTO oom_enterprise.e_helpdesk_sla_status VALUES
 (61, 101, 41, 12, now() - interval '28 hours', now() - interval '20 hours', 8, now() - interval '30 hours'),
 (62, 101, 42, 14, now() + interval '30 days', NULL, 0, now() - interval '30 hours'),
 (63, 102, 42, 14, '2024-03-05 10:00:00', '2024-03-04 10:00:00', 0, '2024-03-01 08:30:00'),
 (64, 103, 42, 14, NULL, NULL, 0, now() - interval '9 days'),
 (65, 103, 41, 12, now() - interval '8 days', NULL, 0, now() - interval '9 days');
SELECT oom_enterprise.keep('helpdesk_sla_status');

-- Chatter, a file, a follower and a rating, parked by strip.sql; an activity it kept.
INSERT INTO mail_message (id, model, res_id, message_type, subtype_id, author_id, body, date, email_from, create_uid, create_date)
SELECT m.id, 'oom:helpdesk.ticket', 101, m.kind, d.res_id, m.author, m.body, m.at, 'x@helpdesk.example.com', 2, m.at
  FROM (VALUES (9900001, 'email', 'mt_comment', 9011, '<p>My oven stays cold.</p>', now()::timestamp - interval '30 hours'),
               (9900002, 'comment', 'mt_note', 9001, '<p>Check the fuse first.</p>', now()::timestamp - interval '25 hours'),
               (9900003, 'comment', 'mt_comment', 9001, '<p>We are coming over.</p>', now()::timestamp - interval '20 hours'))
       AS m(id, kind, subtype, author, body, at)
  JOIN ir_model_data d ON d.module = 'mail' AND d.name = m.subtype;
INSERT INTO mail_followers (res_model, res_id, partner_id) VALUES ('oom:helpdesk.ticket', 101, 9011), ('oom:helpdesk.team', 1, 9001);
INSERT INTO ir_attachment (id, name, res_model, res_id, type, url, company_id)
VALUES (9900001, 'oven.txt', 'oom:helpdesk.ticket', 101, 'url', 'https://files.example.com/oven.txt', 1),
       (9900002, 'inside.txt', 'oom:helpdesk.ticket', 105, 'url', 'https://files.example.com/inside.txt', 1);
INSERT INTO rating_rating (res_model, res_id, parent_res_model, parent_res_id, rating, consumed, feedback, partner_id, rated_partner_id)
VALUES ('oom:helpdesk.ticket', 102, 'helpdesk.team', 1, 5, true, 'Quick and kind', 9010, 9002);
CREATE TABLE oom_enterprise.e_mail_activity AS SELECT * FROM mail_activity WHERE false;
INSERT INTO oom_enterprise.e_mail_activity (id, res_model, res_id, activity_type_id, user_id, date_deadline, summary, active)
SELECT 9900001, 'helpdesk.ticket', 101, res_id, 9001, current_date + 1, 'Order a fuse', true
  FROM ir_model_data WHERE module = 'mail' AND name = 'mail_activity_data_todo';
SELECT oom_enterprise.keep('mail_activity', 'rows');

-- With Sales or Timesheets installed: an order and hours on the first ticket.
DO $$ BEGIN
  IF to_regclass('public.sale_order') IS NOT NULL THEN
    INSERT INTO sale_order (id, name, partner_id, partner_invoice_id, partner_shipping_id, company_id, date_order, state)
    VALUES (6001, 'S6001', 9010, 9010, 9010, 1, now(), 'sale');
  END IF;
  IF to_regclass('public.account_analytic_line') IS NOT NULL THEN
    INSERT INTO account_analytic_line (id, name, date, unit_amount, amount, company_id, partner_id)
    VALUES (7001, 'Looked at the oven', current_date, 1.5, 0, 1, 9010);
  END IF;
END $$;
CREATE TABLE oom_enterprise.e_account_analytic_line (id int, helpdesk_ticket_id int);
INSERT INTO oom_enterprise.e_account_analytic_line VALUES (7001, 101);
SELECT oom_enterprise.keep('account_analytic_line', 'columns');

-- Fields the customer made on a ticket, and one on a contact that points to a ticket.
ALTER TABLE oom_enterprise.e_helpdesk_ticket ADD x_machine_id int, ADD x_kind text, ADD x_next date,
  ADD x_cost numeric, ADD x_total numeric, ADD x_label jsonb, ADD x_about text;
UPDATE oom_enterprise.e_helpdesk_ticket SET x_machine_id = 9010, x_kind = 'gas', x_next = '2024-05-01',
  x_cost = 12.5, x_total = 25, x_label = '{"en_US": "Big", "nl_NL": "Groot"}', x_about = 'helpdesk.ticket,102' WHERE id = 101;
UPDATE oom_enterprise.e_helpdesk_ticket SET x_machine_id = 7777 WHERE id = 102;  -- that contact is gone
CREATE TABLE oom_enterprise.e_x_ticket_partner_rel (ticket_id int, partner_id int);
INSERT INTO oom_enterprise.e_x_ticket_partner_rel VALUES (101, 9010), (101, 9011), (102, 7777);
SELECT oom_enterprise.keep('x_ticket_partner_rel', 'pairs');
CREATE TABLE oom_enterprise.e_res_partner (id int, x_ticket_id int);
INSERT INTO oom_enterprise.e_res_partner VALUES (9010, 102), (9011, 101);
SELECT oom_enterprise.keep('res_partner', 'columns');
INSERT INTO oom_enterprise.asked (id, model, name) VALUES (1, 'x_sheet', 'x_ok');
INSERT INTO oom_enterprise.fields SELECT m, n, t, r, l, 'manual', link, a, b,
  '{"index": false, "copied": true, "readonly": false}'::jsonb || jsonb_build_object('field_description', l) || own FROM (VALUES
  ('helpdesk.ticket', 'x_studio_floor', 'char', NULL, 'Floor', NULL, NULL, NULL, '{"required": true}'::jsonb),
  ('helpdesk.ticket', 'x_machine_id', 'many2one', 'res.partner', 'Machine', NULL, NULL, NULL, '{"on_delete": "set null"}'),
  ('helpdesk.ticket', 'x_kind', 'selection', NULL, 'Kind', NULL, NULL, NULL,
   '{"selection": [["gas", {"en_US": "Gas"}], ["power", {"en_US": "Power"}]]}'),
  ('helpdesk.ticket', 'x_next', 'date', NULL, 'Next Visit', NULL, NULL, NULL, '{"field_description": {"en_US": "Next Visit"}}'),
  ('helpdesk.ticket', 'x_cost', 'float', NULL, 'Cost', NULL, NULL, NULL, '{}'),
  ('helpdesk.ticket', 'x_total', 'float', NULL, 'Total', NULL, NULL, NULL,
   '{"compute": "for r in self: r[''x_total''] = r.x_cost * 2", "depends": "x_cost"}'),
  ('helpdesk.ticket', 'x_label', 'char', NULL, 'Label', NULL, NULL, NULL, '{"translate": true}'),
  ('helpdesk.ticket', 'x_about', 'reference', NULL, 'About', NULL, NULL, NULL,
   '{"selection": [["helpdesk.ticket", {"en_US": "Ticket"}]]}'),
  ('helpdesk.ticket', 'x_people', 'many2many', 'res.partner', 'People', 'x_ticket_partner_rel', 'ticket_id', 'partner_id', '{}'),
  ('helpdesk.ticket', 'x_contact_ids', 'one2many', 'res.partner', 'Contacts', NULL, NULL, NULL, '{"relation_field": "x_ticket_id"}'),
  ('x_sheet', 'x_ok', 'boolean', NULL, 'Fine?', NULL, NULL, NULL, '{}'),
  ('res.partner', 'x_ticket_id', 'many2one', 'helpdesk.ticket', 'Last Ticket', NULL, NULL, NULL, '{}')
) v(m, n, t, r, l, link, a, b, own);

-- What Open Helpdesk has beside OCA's (helpdesk_more.py): who gets which tag, the text a stage sends,
-- the switches of a team, and what was made from a ticket.
CREATE TABLE oom_enterprise.e_helpdesk_tag_member (id int, of_team int);
INSERT INTO oom_enterprise.e_helpdesk_tag_member VALUES (1, 2), (2, 2), (3, 1);
SELECT oom_enterprise.keep('helpdesk_tag_member');
CREATE TABLE oom_enterprise.e_tag_member_tags (m int, t int);
INSERT INTO oom_enterprise.e_tag_member_tags VALUES (1, 21), (2, 22), (3, 22);
CREATE TABLE oom_enterprise.e_tag_member_users (m int, u int);
INSERT INTO oom_enterprise.e_tag_member_users VALUES (1, 9002), (2, 7777), (3, 9001);
SELECT oom_enterprise.keep('tag_member_tags', 'pairs'), oom_enterprise.keep('tag_member_users', 'pairs');
ALTER TABLE oom_enterprise.e_helpdesk_stage ADD text_id int;
UPDATE oom_enterprise.e_helpdesk_stage SET text_id = 801 WHERE id = 12;
UPDATE oom_enterprise.e_helpdesk_stage SET text_id = 802 WHERE id = 13;
CREATE TABLE oom_enterprise.e_sms_template (id int, name jsonb, body jsonb);
INSERT INTO oom_enterprise.e_sms_template VALUES
  (801, '{"en_US": "Busy"}', '{"en_US": "We work on {{ object.ticket_ref }}", "nl_NL": "Bezig met {{ object.ticket_ref }}"}'),
  (802, '{"en_US": "Broken"}', '{"en_US": "{{ object.gone_field }}"}');
SELECT oom_enterprise.keep('sms_template', 'rows');
ALTER TABLE oom_enterprise.e_helpdesk_team ADD goods_back bool;
UPDATE oom_enterprise.e_helpdesk_team SET goods_back = (id = 2);
CREATE TABLE oom_enterprise.e_stock_picking (id int, from_ticket int);
SELECT oom_enterprise.keep('stock_picking', 'columns');
DO $$ BEGIN
  IF to_regclass('public.stock_picking') IS NOT NULL THEN
    INSERT INTO stock_picking (id, name, picking_type_id, location_id, location_dest_id, move_type, state, company_id)
    SELECT 8001, 'BACK/1', t.id, t.default_location_src_id, t.default_location_dest_id, 'direct', 'draft', 1
      FROM stock_picking_type t WHERE t.code = 'internal' LIMIT 1;
    INSERT INTO oom_enterprise.e_stock_picking VALUES (8001, 101);
  END IF;
END $$;
INSERT INTO oom_enterprise.fields VALUES
  ('helpdesk.tag.member', 'of_team', 'many2one', 'helpdesk.team', 'Team', 'base', NULL, NULL, NULL),
  ('helpdesk.tag.member', 'tags', 'many2many', 'helpdesk.tag', 'Tags', 'base', 'tag_member_tags', 'm', 't'),
  ('helpdesk.tag.member', 'users', 'many2many', 'res.users', 'Users', 'base', 'tag_member_users', 'm', 'u'),
  ('helpdesk.stage', 'text_id', 'many2one', 'sms.template', 'SMS Template', 'base', NULL, NULL, NULL),
  ('helpdesk.team', 'goods_back', 'boolean', NULL, 'Returns', 'base', NULL, NULL, NULL),
  ('stock.picking', 'from_ticket', 'many2one', 'helpdesk.ticket', 'Ticket', 'base', NULL, NULL, NULL);
