-- Invented demo rows, with table and column names of our own: found by type and label.
CREATE TABLE oom_enterprise.e_hr_applicant (id int, c_by int);
SELECT oom_enterprise.keep('hr_applicant', 'columns');
UPDATE oom_enterprise.tables SET module = 'hr_recruitment' WHERE name = 'hr_applicant';
INSERT INTO oom_enterprise.fields (model, name, ttype, relation, label) VALUES
  ('hr.applicant', 'c_by', 'many2one', 'res.users', 'Referred By User');
