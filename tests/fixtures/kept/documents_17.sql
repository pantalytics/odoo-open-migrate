-- A small Enterprise Documents of 17.0, as strip.sql leaves it: folders in their own table,
-- access by user group. Every name is invented.
INSERT INTO res_partner (id, name, active, type, commercial_partner_id, complete_name)
SELECT i, n, true, 'contact', i, n FROM (VALUES
 (9001, 'Rowan Clerk'), (9002, 'Sky Lead'), (9003, 'Robin Other'), (9004, 'Bo Manager')) AS v(i, n);
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type)
SELECT i, l, i, 1, true, false, 'email' FROM (VALUES (9001, 'rowan'), (9002, 'sky'), (9003, 'robin'), (9004, 'bo')) AS v(i, l);
INSERT INTO res_company_users_rel (cid, user_id) SELECT 1, id FROM res_users WHERE id BETWEEN 9001 AND 9004;
INSERT INTO res_groups (id, name) VALUES (9100, '{"en_US": "Finance team"}');
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, u.id FROM ir_model_data d, res_users u
 WHERE d.module = 'base' AND d.name = 'group_user' AND u.id BETWEEN 9001 AND 9004;
INSERT INTO res_groups_users_rel (gid, uid) VALUES (9100, 9002);

-- Robin has no Documents app. 8103 is a group of an Enterprise app that goes too.
CREATE TABLE oom_enterprise.e_res_groups_users_rel (uid int, gid int, group_name text);
INSERT INTO oom_enterprise.e_res_groups_users_rel VALUES
 (9001, 8101, 'documents.group_documents_user'), (9002, 8101, 'documents.group_documents_user'),
 (9004, 8101, 'documents.group_documents_user'), (9004, 8102, 'documents.group_documents_manager'),
 (9001, 8103, 'hr_payroll.group_hr_payroll_user');
SELECT oom_enterprise.keep('res_groups_users_rel', 'pairs');

CREATE TABLE oom_enterprise.e_documents_folder (id int, name jsonb, parent_folder_id int, company_id int, sequence int,
  user_specific bool, user_specific_write bool, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_documents_folder (id, name, parent_folder_id, user_specific, user_specific_write, create_uid, create_date)
SELECT i, jsonb_build_object('en_US', n), p, r, w, 1, '2022-01-01' FROM (VALUES
 (1, 'Internal', NULL, false, false),   -- no groups: for who has the app
 (2, 'Finance', 1, false, false),       -- Finance team
 (3, 'Own', NULL, true, false),         -- everyone reads what is theirs
 (4, 'Official', NULL, false, false),   -- Documents managers change, Documents users read
 (5, 'Payslips', NULL, false, false),   -- a group that is gone
 (6, 'Hand in', NULL, false, true),     -- Documents users read all and change what is theirs
 (7, 'Unknown', NULL, false, false)     -- a group nobody knows
) AS v(i, n, p, r, w);
SELECT oom_enterprise.keep('documents_folder');
CREATE TABLE oom_enterprise.e_documents_folder_res_groups_rel (documents_folder_id int, res_groups_id int);
INSERT INTO oom_enterprise.e_documents_folder_res_groups_rel VALUES (2, 9100), (4, 8102), (5, 8103), (6, 8101), (7, 7777);
SELECT oom_enterprise.keep('documents_folder_res_groups_rel', 'pairs');
CREATE TABLE oom_enterprise.e_documents_folder_read_groups (documents_folder_id int, res_groups_id int);
INSERT INTO oom_enterprise.e_documents_folder_read_groups SELECT 3, res_id FROM ir_model_data WHERE module = 'base' AND name = 'group_user';
INSERT INTO oom_enterprise.e_documents_folder_read_groups VALUES (4, 8101);
SELECT oom_enterprise.keep('documents_folder_read_groups', 'pairs');

CREATE TABLE oom_enterprise.e_documents_facet (id int, name jsonb, folder_id int);
INSERT INTO oom_enterprise.e_documents_facet VALUES (1, '{"en_US": "Status"}', 2);
SELECT oom_enterprise.keep('documents_facet');
CREATE TABLE oom_enterprise.e_documents_tag (id int, name jsonb, facet_id int);
INSERT INTO oom_enterprise.e_documents_tag VALUES (1, '{"en_US": "Inbox"}', 1);
SELECT oom_enterprise.keep('documents_tag');
CREATE TABLE oom_enterprise.e_document_tag_rel (documents_document_id int, documents_tag_id int);
INSERT INTO oom_enterprise.e_document_tag_rel VALUES (2, 1);
SELECT oom_enterprise.keep('document_tag_rel', 'pairs');
CREATE TABLE oom_enterprise.e_documents_share (id int, name text, folder_id int, access_token text);
INSERT INTO oom_enterprise.e_documents_share VALUES (1, 'For the accountant', 2, 'x');
SELECT oom_enterprise.keep('documents_share');

CREATE TABLE oom_enterprise.e_documents_document (id int, name text, type text, folder_id int, active bool, owner_id int,
  partner_id int, company_id int, attachment_id int, res_model text, res_id int, url text, create_uid int, create_date timestamp,
  write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_documents_document (id, name, type, folder_id, active, owner_id, company_id, attachment_id, res_model, res_id, create_uid, create_date)
SELECT i, n, 'binary', f, true, o, 1, 7000 + i, 'documents.document', i, 9003, '2022-02-01' FROM (VALUES
 (1, 'all.txt', 1, 9001), (2, 'finance.txt', 2, 9001), (3, 'mine.txt', 3, 9001), (4, 'rules.txt', 4, 9004),
 (5, 'payslip.txt', 5, 9004), (6, 'homework.txt', 6, 9001), (7, 'odd.txt', 7, 9001)) AS v(i, n, f, o);
SELECT oom_enterprise.keep('documents_document');
INSERT INTO ir_attachment (id, name, type, mimetype, file_size, checksum, db_datas, res_model, res_id)
SELECT 7000 + i, 'x', 'binary', 'text/plain', 1, 'x', 'x', 'oom:documents.document', i FROM generate_series(1, 7) i;
SELECT setval('ir_attachment_id_seq', 9000), setval('res_groups_id_seq', 9200);
