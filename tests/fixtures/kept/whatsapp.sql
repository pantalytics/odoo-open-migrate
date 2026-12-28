-- Invented demo rows, with table and column names of our own: found by type and label.
CREATE TABLE oom_enterprise.e_x_wa (id int, c_name text, c_nr text, c_acc text, c_app text, c_token text, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_x_wa VALUES
  (1, 'Our number', '111', '222', '333', 'HUSH', 2, '2025-03-01 09:00', 2, '2025-03-02 09:00');
SELECT oom_enterprise.keep('x_wa');
UPDATE oom_enterprise.tables SET module = 'whatsapp' WHERE name = 'x_wa';
CREATE TABLE oom_enterprise.e_x_text (id int, c_name text, c_body text, c_lang text, c_cat text, c_model int, c_head text, c_head_text text, c_wa int, c_foot text, c_status text, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
SELECT oom_enterprise.keep('x_text');
UPDATE oom_enterprise.tables SET module = 'whatsapp' WHERE name = 'x_text';
CREATE TABLE oom_enterprise.e_x_hole (id int, c_name text, c_place text, c_kind text, c_path text, c_try text, c_text int, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_x_hole VALUES
  (1, '{{1}}', 'body', 'field', 'name', 'Ann', 1, 2, '2025-03-01 09:00', 2, '2025-03-02 09:00'),
  (2, '{{2}}', 'body', 'user_name', NULL, 'Bob', 1, 2, '2025-03-01 09:00', 2, '2025-03-02 09:00'),
  (3, '{{9}}', 'body', 'free_text', NULL, 'x', 1, 2, '2025-03-01 09:00', 2, '2025-03-02 09:00');
SELECT oom_enterprise.keep('x_hole');
UPDATE oom_enterprise.tables SET module = 'whatsapp' WHERE name = 'x_hole';
CREATE TABLE oom_enterprise.e_x_wa_users (w int, u int);
INSERT INTO oom_enterprise.e_x_wa_users VALUES (1, 2);
INSERT INTO oom_enterprise.tables VALUES ('x_wa_users', 'e_x_wa_users', 'table', NULL, 'whatsapp');
INSERT INTO oom_enterprise.fields (model, name, ttype, relation, label) VALUES
  ('x.wa', 'c_name', 'char', NULL, 'Name'),
  ('x.wa', 'c_nr', 'char', NULL, 'Phone Number ID'),
  ('x.wa', 'c_acc', 'char', NULL, 'Account ID'),
  ('x.wa', 'c_app', 'char', NULL, 'App ID'),
  ('x.wa', 'c_token', 'char', NULL, 'Access Token'),
  ('x.text', 'c_name', 'char', NULL, 'Name'),
  ('x.text', 'c_body', 'text', NULL, 'Body'),
  ('x.text', 'c_lang', 'selection', NULL, 'Language'),
  ('x.text', 'c_cat', 'selection', NULL, 'Category'),
  ('x.text', 'c_model', 'many2one', 'ir.model', 'Applies to'),
  ('x.text', 'c_head', 'selection', NULL, 'Header Type'),
  ('x.text', 'c_head_text', 'char', NULL, 'Template Header Text'),
  ('x.text', 'c_wa', 'many2one', 'x.wa', 'Account'),
  ('x.text', 'c_foot', 'char', NULL, 'Footer Message'),
  ('x.text', 'c_status', 'selection', NULL, 'Status'),
  ('x.hole', 'c_name', 'char', NULL, 'Placeholder'),
  ('x.hole', 'c_place', 'selection', NULL, 'Variable location'),
  ('x.hole', 'c_kind', 'selection', NULL, 'Type'),
  ('x.hole', 'c_path', 'char', NULL, 'Field'),
  ('x.hole', 'c_try', 'char', NULL, 'Sample Value'),
  ('x.hole', 'c_text', 'many2one', 'x.text', 'Template');
INSERT INTO oom_enterprise.fields (model, name, ttype, relation, label, link, link_from, link_to) VALUES
  ('x.wa', 'c_users', 'many2many', 'res.users', 'Notify users', 'x_wa_users', 'w', 'u');
