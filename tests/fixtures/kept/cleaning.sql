-- Invented demo rows, with table and column names of our own: found by type and label.
CREATE TABLE oom_enterprise.e_x_look (id int, c_name text, c_model int, c_only text, active boolean, c_score int);
SELECT oom_enterprise.keep('x_look');
UPDATE oom_enterprise.tables SET module = 'data_merge' WHERE name = 'x_look';
CREATE TABLE oom_enterprise.e_x_look_at (id int, c_rule int, c_field int, c_how text);
SELECT oom_enterprise.keep('x_look_at');
UPDATE oom_enterprise.tables SET module = 'data_merge' WHERE name = 'x_look_at';
CREATE TABLE oom_enterprise.e_x_tidy (id int, c_field int, c_do text, c_trim text, c_case text);
SELECT oom_enterprise.keep('x_tidy');
UPDATE oom_enterprise.tables SET module = 'data_cleaning' WHERE name = 'x_tidy';
INSERT INTO oom_enterprise.fields (model, name, ttype, relation, label) VALUES
  ('x.look', 'c_name', 'char', NULL, 'Name'),
  ('x.look', 'c_model', 'many2one', 'ir.model', 'Model'),
  ('x.look', 'c_only', 'char', NULL, 'Domain'),
  ('x.look.at', 'c_rule', 'many2one', 'x.look', 'Deduplication Rule'),
  ('x.look.at', 'c_field', 'many2one', 'ir.model.fields', 'Unique ID Field'),
  ('x.look.at', 'c_how', 'selection', NULL, 'Match If'),
  ('x.tidy', 'c_field', 'many2one', 'ir.model.fields', 'Field To Clean'),
  ('x.tidy', 'c_do', 'selection', NULL, 'Action'),
  ('x.tidy', 'c_trim', 'selection', NULL, 'Trim'),
  ('x.tidy', 'c_case', 'selection', NULL, 'Case');
