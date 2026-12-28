-- Invented demo rows, with table and column names of our own: found by type and label.
INSERT INTO utm_campaign (id, name, title, stage_id, user_id, active) VALUES
  (901, 'Easter', '{"en_US": "Easter"}', (SELECT min(id) FROM utm_stage), 2, true);
INSERT INTO ir_attachment (id, name, type, res_model, res_id) VALUES (900001, 'p.png', 'binary', 'oom:x.story', 1);
CREATE TABLE oom_enterprise.e_x_story (id int, c_text text, c_step text, c_plan timestamp, c_out timestamp, c_camp int, c_firm int, active boolean, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_x_story VALUES
  (1, 'Old news', 'posted', '2025-04-01 08:00', '2025-04-01 09:00', 901, 1, true, 2, '2025-03-01 09:00', 2, '2025-03-02 09:00'),
  (2, 'To come', 'scheduled', '2030-01-01 09:00', NULL, NULL, 1, true, 2, '2025-03-01 09:00', 2, '2025-03-02 09:00'),
  (3, 'Idea', 'draft', NULL, NULL, 77777, 1, true, 2, '2025-03-01 09:00', 2, '2025-03-02 09:00');
SELECT oom_enterprise.keep('x_story');
UPDATE oom_enterprise.tables SET module = 'social' WHERE name = 'x_story';
CREATE TABLE oom_enterprise.e_x_story_on (id int, c_story int, c_acc int, c_seen int, c_like int, c_url text, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_x_story_on VALUES
  (1, 1, 1, 900, 40, 'https://example.com/1', 2, '2025-03-01 09:00', 2, '2025-03-02 09:00'),
  (2, 1, 2, 10, 1, 'javascript:alert(1)', 2, '2025-03-01 09:00', 2, '2025-03-02 09:00'),
  (3, 2, 1, 0, 0, NULL, 2, '2025-03-01 09:00', 2, '2025-03-02 09:00');
SELECT oom_enterprise.keep('x_story_on');
UPDATE oom_enterprise.tables SET module = 'social' WHERE name = 'x_story_on';
CREATE TABLE oom_enterprise.e_x_page (id int, c_name text, c_kind int, c_key text, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_x_page VALUES
  (1, 'Bakery Page', 1, 'HUSH', 2, '2025-03-01 09:00', 2, '2025-03-02 09:00'),
  (2, 'Bakery', 2, 'HUSH', 2, '2025-03-01 09:00', 2, '2025-03-02 09:00');
SELECT oom_enterprise.keep('x_page');
UPDATE oom_enterprise.tables SET module = 'social' WHERE name = 'x_page';
CREATE TABLE oom_enterprise.e_x_kind (id int, name text);
INSERT INTO oom_enterprise.e_x_kind VALUES
  (1, 'Facebook'),
  (2, 'LinkedIn');
SELECT oom_enterprise.keep('x_kind');
UPDATE oom_enterprise.tables SET module = 'social' WHERE name = 'x_kind';
CREATE TABLE oom_enterprise.e_x_story_pic (s int, a int);
INSERT INTO oom_enterprise.e_x_story_pic VALUES (1, 900001);
INSERT INTO oom_enterprise.tables VALUES ('x_story_pic', 'e_x_story_pic', 'table', NULL, 'social');
INSERT INTO oom_enterprise.fields (model, name, ttype, relation, label) VALUES
  ('x.story', 'c_text', 'text', NULL, 'Message'),
  ('x.story', 'c_step', 'selection', NULL, 'Status'),
  ('x.story', 'c_plan', 'datetime', NULL, 'Scheduled Date'),
  ('x.story', 'c_out', 'datetime', NULL, 'Published Date'),
  ('x.story', 'c_camp', 'many2one', 'utm.campaign', 'Campaign'),
  ('x.story', 'c_firm', 'many2one', 'res.company', 'Company'),
  ('x.story.on', 'c_story', 'many2one', 'x.story', 'Social Post'),
  ('x.story.on', 'c_acc', 'many2one', 'x.page', 'Social Account'),
  ('x.story.on', 'c_seen', 'integer', NULL, 'Impressions'),
  ('x.story.on', 'c_like', 'integer', NULL, 'Likes'),
  ('x.story.on', 'c_url', 'char', NULL, 'Post Link'),
  ('x.page', 'c_name', 'char', NULL, 'Name'),
  ('x.page', 'c_kind', 'many2one', 'x.kind', 'Social Media'),
  ('x.page', 'c_key', 'char', NULL, 'Access Token');
INSERT INTO oom_enterprise.fields (model, name, ttype, relation, label, link, link_from, link_to) VALUES
  ('x.story', 'c_pics', 'many2many', 'ir.attachment', 'Images', 'x_story_pic', 's', 'a');
