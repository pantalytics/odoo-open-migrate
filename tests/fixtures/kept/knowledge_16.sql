-- A small Enterprise Knowledge of 16.0, as strip.sql leaves it: no templates, no trash flag, and
-- the parts of a text that need the app are "behaviors". Every name is invented.
INSERT INTO res_partner (id, name, email, active, type, commercial_partner_id, complete_name)
VALUES (9001, 'Rowan Clerk', 'rowan@wiki.example.com', true, 'contact', 9001, 'Rowan Clerk'),
       (9002, 'Sky Lead', 'sky@wiki.example.com', true, 'contact', 9002, 'Sky Lead');
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type)
VALUES (9001, 'rowan', 9001, 1, true, false, 'email'), (9002, 'sky', 9002, 1, true, false, 'email');
INSERT INTO res_company_users_rel (cid, user_id) VALUES (1, 9001), (1, 9002);
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, u.id FROM ir_model_data d, res_users u
 WHERE d.module = 'base' AND d.name = 'group_user' AND u.id IN (9001, 9002);
CREATE TABLE oom_enterprise.e_res_groups_users_rel (uid int, gid int, group_name text);
SELECT oom_enterprise.keep('res_groups_users_rel', 'pairs');

CREATE TABLE oom_enterprise.e_knowledge_article (id int, name text, icon text, body text, parent_id int, sequence int, active bool,
  category text, internal_permission text, is_desynchronized bool, is_article_item bool, is_locked bool, full_width bool,
  article_properties jsonb, article_properties_definition jsonb, cover_image_id int, last_edition_uid int, last_edition_date timestamp,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_knowledge_article (id, name, icon, body, parent_id, active, category, internal_permission, is_desynchronized,
  is_article_item, article_properties, last_edition_uid, last_edition_date, create_uid, create_date, write_uid, write_date)
SELECT i, n, NULL, b, p, a, c, ip, d, it, pr::jsonb, 9001, '2022-11-02 10:00', 9001, '2022-11-01 09:00', 9001, '2022-11-02 10:00' FROM (VALUES
 (1, 'Projects', '<p>All of them.</p><div class="o_knowledge_behavior_anchor o_knowledge_behavior_type_articles_structure"><ol><li><a href="/knowledge/article/2">Bridge</a></li></ol></div>', NULL, true, 'workspace', 'read', false, false, NULL),
 (2, 'Bridge', '<p>See <a href="https://old.example.com/knowledge/article/1">Projects</a> and <a class="o_image" href="/web/content/7002?download=true">plan</a>.</p>', 1, true, 'workspace', NULL, false, true, '{"a1": "done"}'),
 (3, 'Diary', '<p>Mine</p>', NULL, true, 'private', 'none', false, false, NULL),
 (4, 'Shared list', '<p>Ours</p>', NULL, true, 'shared', 'none', false, false, NULL),
 (5, 'Archived', '<p>Old</p>', NULL, false, 'workspace', 'write', false, false, NULL)
) AS v(i, n, b, p, a, c, ip, d, it, pr);
SELECT oom_enterprise.keep('knowledge_article');
CREATE TABLE oom_enterprise.e_knowledge_article_member (id int, article_id int, partner_id int, permission text);
INSERT INTO oom_enterprise.e_knowledge_article_member VALUES (1, 1, 9002, 'write'), (2, 3, 9001, 'write'), (3, 4, 9001, 'write'), (4, 4, 9002, 'read');
SELECT oom_enterprise.keep('knowledge_article_member');
INSERT INTO ir_attachment (id, name, type, mimetype, db_datas, res_model, res_id, public)
VALUES (7002, 'plan.txt', 'binary', 'text/plain', 'plan', 'oom:knowledge.article', 2, false);
SELECT setval('ir_attachment_id_seq', 9000);
