-- A small Enterprise Knowledge of 19.0, as strip.sql leaves it. Every name is invented.
INSERT INTO res_partner (id, name, email, active, type, is_company, commercial_partner_id, complete_name)
VALUES (9001, 'Rowan Clerk', 'rowan@wiki.example.com', true, 'contact', false, 9001, 'Rowan Clerk'),
       (9002, 'Sky Lead', 'sky@wiki.example.com', true, 'contact', false, 9002, 'Sky Lead'),
       (9003, 'Kim Guest', 'kim@guest.example.com', true, 'contact', false, 9003, 'Kim Guest'),
       (9004, 'Ada Admin', 'ada@wiki.example.com', true, 'contact', false, 9004, 'Ada Admin');
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type)
VALUES (9001, 'rowan', 9001, 1, true, false, 'email'), (9002, 'sky', 9002, 1, true, false, 'email'),
       (9004, 'ada', 9004, 1, true, false, 'email');
INSERT INTO res_company_users_rel (cid, user_id) VALUES (1, 9001), (1, 9002), (1, 9004);
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, u.id FROM ir_model_data d, res_users u
 WHERE d.module = 'base' AND (d.name = 'group_user' AND u.id IN (9001, 9002) OR d.name = 'group_system' AND u.id = 9004);

-- Who had Enterprise's own user groups: strip.sql, section 3.
CREATE TABLE oom_enterprise.e_res_groups_users_rel (uid int, gid int, group_name text);
INSERT INTO oom_enterprise.e_res_groups_users_rel VALUES (9004, 8201, 'knowledge.group_of_its_own');
SELECT oom_enterprise.keep('res_groups_users_rel', 'pairs');

CREATE TABLE oom_enterprise.e_knowledge_cover (id int, attachment_id int);
INSERT INTO oom_enterprise.e_knowledge_cover VALUES (1, 7001);
SELECT oom_enterprise.keep('knowledge_cover');
CREATE TABLE oom_enterprise.e_knowledge_article (id int, name text, icon text, body text, parent_id int, sequence int, active bool,
  category text, internal_permission text, inherited_permission text, is_desynchronized bool, is_article_item bool, is_template bool,
  template_name jsonb, to_delete bool, cover_image_id int, last_edition_uid int, last_edition_date timestamp,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_knowledge_article VALUES
 (1, 'Handbook', '📘', '<p>Welcome. See <a href="/knowledge/article/3">hours</a>.</p>', NULL, 1, true, 'workspace', 'write', 'write', false, false, false, NULL, false, 1, 9002, '2024-05-02 10:00', 9001, '2023-01-02 09:00', 9001, '2025-01-01 09:00'),
 (2, 'Office', NULL, '<p><br></p>', 1, 2, true, 'workspace', NULL, 'write', false, false, false, NULL, false, NULL, 9001, '2023-02-02 10:00', 9001, '2023-02-02 09:00', 9001, '2023-02-02 09:00'),
 (3, 'Opening hours', '⏰', '<p>Nine to five.</p><script>alert(1)</script>', 2, 1, true, 'workspace', NULL, 'write', false, false, false, NULL, false, NULL, 9001, '2023-03-02 10:00', 9001, '2023-03-02 09:00', 9001, '2023-03-02 09:00'),
 (4, 'Salaries', NULL, '<p>Secret</p>', 1, 3, true, 'workspace', 'none', 'none', true, false, false, NULL, false, NULL, 9002, '2023-03-02 10:00', 9002, '2023-03-02 09:00', 9002, '2023-03-02 09:00'),
 (5, 'My notes', NULL, '<p>Mine</p>', NULL, 1, true, 'private', 'none', 'none', false, false, false, NULL, false, NULL, 9001, '2023-03-02 10:00', 9001, '2023-03-02 09:00', 9001, '2023-03-02 09:00'),
 (6, 'Left behind', NULL, '<p>Of someone who left</p>', NULL, 1, true, 'private', 'none', 'none', false, false, false, NULL, false, NULL, 7777, '2023-03-02 10:00', 7777, '2023-03-02 09:00', 7777, '2023-03-02 09:00'),
 (7, 'Old plan', NULL, '<p>Bin</p>', NULL, 1, false, 'workspace', 'read', 'read', false, false, false, NULL, true, NULL, 9001, '2023-03-02 10:00', 9001, '2023-03-02 09:00', 9001, '2023-03-02 09:00'),
 (8, NULL, NULL, '<p>Template</p>', NULL, 1, true, 'workspace', 'write', 'write', false, false, true, '{"en_US": "Meeting"}', false, NULL, 1, '2023-03-02 10:00', 1, '2023-03-02 09:00', 1, '2023-03-02 09:00'),
 (9, 'Pay day', NULL, '<p>The 25th</p>', 4, 1, true, 'workspace', 'read', 'read', true, false, false, NULL, false, NULL, 9002, '2023-03-02 10:00', 9002, '2023-03-02 09:00', 9002, '2023-03-02 09:00');
SELECT oom_enterprise.keep('knowledge_article');
CREATE TABLE oom_enterprise.e_knowledge_article_member (id int, article_id int, partner_id int, permission text);
INSERT INTO oom_enterprise.e_knowledge_article_member VALUES (1, 4, 9002, 'write'), (2, 5, 9001, 'write'), (3, 6, 7777, 'write'), (4, 4, 9003, 'read');
SELECT oom_enterprise.keep('knowledge_article_member');
CREATE TABLE oom_enterprise.e_knowledge_article_favorite (id int, article_id int, user_id int, sequence int);
INSERT INTO oom_enterprise.e_knowledge_article_favorite VALUES (1, 3, 9001, 1);
SELECT oom_enterprise.keep('knowledge_article_favorite');

INSERT INTO ir_attachment (id, name, type, mimetype, db_datas, res_model, res_id, public) VALUES
 (7001, 'cover.txt', 'binary', 'text/plain', 'cover', 'oom:knowledge.cover', 1, true),
 (7002, 'hours.txt', 'binary', 'text/plain', 'hours', 'oom:knowledge.article', 3, false);
INSERT INTO mail_message (id, model, res_id, body, message_type, author_id, date, create_uid, create_date)
VALUES (8001, 'oom:knowledge.article', 1, '<p>Nice work.</p>', 'comment', 9002, '2023-02-03 11:31', 9002, '2023-02-03 11:31');
SELECT setval('ir_attachment_id_seq', 9000), setval('mail_message_id_seq', 9000);
