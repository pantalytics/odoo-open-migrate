-- Invented demo rows, with table and column names of our own: found by type and label.
INSERT INTO res_partner (id, name, complete_name, active, type) VALUES
  (901, 'Anna', 'Anna', true, 'contact'), (902, 'Bram', 'Bram', true, 'contact'),
  (903, 'Harbour Bakery', 'Harbour Bakery', true, 'contact');
INSERT INTO res_users (id, login, partner_id, company_id, active, notification_type) VALUES
  (901, 'anna', 901, 1, true, 'email'), (902, 'bram', 902, 1, true, 'email');
INSERT INTO res_company_users_rel (cid, user_id) VALUES (1, 901), (1, 902);
INSERT INTO res_groups_users_rel (gid, uid) SELECT res_id, u FROM ir_model_data, (VALUES (901), (902)) v(u)
  WHERE module = 'base' AND name = 'group_user';
CREATE TABLE oom_enterprise.e_x_line (id int, c_name text, c_host text, c_ws text, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_x_line VALUES
  (1, 'Our lines', 'pbx.example.com', 'wss://pbx.example.com', 2, '2025-03-01 09:00', 2, '2025-03-02 09:00');
SELECT oom_enterprise.keep('x_line');
UPDATE oom_enterprise.tables SET module = 'voip' WHERE name = 'x_line';
CREATE TABLE oom_enterprise.e_x_ring (id int, c_nr text, c_dir text, c_step text, c_user int, c_who int, c_from timestamp, c_to timestamp, c_what text, c_line int, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_x_ring VALUES
  (1, '0201234567', 'incoming', 'terminated', 901, 903, '2025-03-01 09:00', '2025-03-01 09:30', 'Call back', 1, 2, '2025-03-01 09:00', 2, '2025-03-02 09:00'),
  (2, '0201234568', 'outgoing', 'missed', 902, 903, NULL, NULL, NULL, NULL, 2, '2025-03-01 09:00', 2, '2025-03-02 09:00'),
  (3, '0201234569', 'incoming', 'terminated', 99999, 88888, '2025-03-01 09:00', '2025-03-01 09:01', NULL, NULL, 2, '2025-03-01 09:00', 2, '2025-03-02 09:00'),
  (4, '0201234560', 'incoming', 'calling', 901, NULL, NULL, NULL, NULL, NULL, 2, '2025-03-01 09:00', 2, '2025-03-02 09:00'),
  (5, '0201234561', 'incoming', 'on_the_moon', 901, NULL, NULL, NULL, NULL, NULL, 2, '2025-03-01 09:00', 2, '2025-03-02 09:00');
SELECT oom_enterprise.keep('x_ring');
UPDATE oom_enterprise.tables SET module = 'voip' WHERE name = 'x_ring';
CREATE TABLE oom_enterprise.e_res_users (id int, c_login text, c_line int, c_secret text);
INSERT INTO oom_enterprise.e_res_users VALUES
  (901, 'anna-line', 1, 'HUSH'),
  (902, NULL, NULL, NULL);
SELECT oom_enterprise.keep('res_users', 'columns');
UPDATE oom_enterprise.tables SET module = 'voip' WHERE name = 'res_users';
INSERT INTO oom_enterprise.fields (model, name, ttype, relation, label) VALUES
  ('x.line', 'c_name', 'char', NULL, 'Name'),
  ('x.line', 'c_host', 'char', NULL, 'OnSIP Domain'),
  ('x.line', 'c_ws', 'char', NULL, 'WebSocket'),
  ('x.ring', 'c_nr', 'char', NULL, 'Phone Number'),
  ('x.ring', 'c_dir', 'selection', NULL, 'Direction'),
  ('x.ring', 'c_step', 'selection', NULL, 'State'),
  ('x.ring', 'c_user', 'many2one', 'res.users', 'Responsible'),
  ('x.ring', 'c_who', 'many2one', 'res.partner', 'Contact'),
  ('x.ring', 'c_from', 'datetime', NULL, 'Start Date'),
  ('x.ring', 'c_to', 'datetime', NULL, 'End Date'),
  ('x.ring', 'c_what', 'char', NULL, 'Activity Name'),
  ('x.ring', 'c_line', 'many2one', 'x.line', 'Provider'),
  ('res.users', 'c_login', 'char', NULL, 'VoIP Username'),
  ('res.users', 'c_line', 'many2one', 'x.line', 'Provider'),
  ('res.users', 'c_secret', 'char', NULL, 'VoIP Secret');
