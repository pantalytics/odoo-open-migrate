-- Invented demo rows, with table and column names of our own: found by type and label.
CREATE TABLE oom_enterprise.e_x_appraisal (id int, c_who int, c_firm int, c_day date, c_step text, c_emp text, c_man text, c_priv text, c_emp_on boolean, c_man_on boolean, c_mark int, active boolean, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
SELECT oom_enterprise.keep('x_appraisal');
UPDATE oom_enterprise.tables SET module = 'hr_appraisal' WHERE name = 'x_appraisal';
CREATE TABLE oom_enterprise.e_x_scale (id int, name jsonb, sequence int, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_x_scale VALUES
  (1, '{"en_US": "Strong"}', 1, 2, '2025-03-01 09:00', 2, '2025-03-02 09:00');
SELECT oom_enterprise.keep('x_scale');
UPDATE oom_enterprise.tables SET module = 'hr_appraisal' WHERE name = 'x_scale';
CREATE TABLE oom_enterprise.e_x_goal (id int, c_who int, c_name text, c_due date, c_done text, c_how text, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
SELECT oom_enterprise.keep('x_goal');
UPDATE oom_enterprise.tables SET module = 'hr_appraisal' WHERE name = 'x_goal';
CREATE TABLE oom_enterprise.e_x_appraisal_people (a int, e int);
INSERT INTO oom_enterprise.tables VALUES ('x_appraisal_people', 'e_x_appraisal_people', 'table', NULL, 'hr_appraisal');
INSERT INTO oom_enterprise.fields (model, name, ttype, relation, label) VALUES
  ('x.appraisal', 'c_who', 'many2one', 'hr.employee', 'Employee'),
  ('x.appraisal', 'c_firm', 'many2one', 'res.company', 'Company'),
  ('x.appraisal', 'c_day', 'date', NULL, 'Appraisal Date'),
  ('x.appraisal', 'c_step', 'selection', NULL, 'Status'),
  ('x.appraisal', 'c_emp', 'html', NULL, 'Employee''s Feedback'),
  ('x.appraisal', 'c_man', 'html', NULL, 'Manager''s Feedback'),
  ('x.appraisal', 'c_priv', 'html', NULL, 'Private Note'),
  ('x.appraisal', 'c_emp_on', 'boolean', NULL, 'Employee Feedback Published'),
  ('x.appraisal', 'c_man_on', 'boolean', NULL, 'Manager Feedback Published'),
  ('x.appraisal', 'c_mark', 'many2one', 'x.scale', 'Final Rating'),
  ('x.scale', 'name', 'char', NULL, 'Name'),
  ('x.goal', 'c_who', 'many2one', 'hr.employee', 'Employee'),
  ('x.goal', 'c_name', 'char', NULL, 'Goal'),
  ('x.goal', 'c_due', 'date', NULL, 'Deadline'),
  ('x.goal', 'c_done', 'selection', NULL, 'Progress'),
  ('x.goal', 'c_how', 'html', NULL, 'Description');
INSERT INTO oom_enterprise.fields (model, name, ttype, relation, label, link, link_from, link_to) VALUES
  ('x.appraisal', 'c_people', 'many2many', 'hr.employee', 'Appraisers', 'x_appraisal_people', 'a', 'e');
