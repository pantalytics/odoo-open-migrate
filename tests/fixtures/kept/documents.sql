-- A small Enterprise Documents of 19.0, as strip.sql leaves it. Every name is invented.
INSERT INTO res_partner (id, name, email, active, type, is_company, commercial_partner_id)
VALUES (9001, 'Rowan Clerk', 'rowan@docs.example.com', true, 'contact', false, 9001),
       (9002, 'Sky Lead', 'sky@docs.example.com', true, 'contact', false, 9002),
       (9003, 'Robin Other', 'robin@docs.example.com', true, 'contact', false, 9003),
       (9004, 'Bo Manager', 'bo@docs.example.com', true, 'contact', false, 9004),
       (9005, 'Ada Admin', 'ada@docs.example.com', true, 'contact', false, 9005),
       (9010, 'Windmill Bakery', 'office@windmill.example.com', true, 'contact', true, 9010),
       (9020, 'Second Company', 'two@docs.example.com', true, 'contact', true, 9020);
UPDATE res_partner SET complete_name = name WHERE id BETWEEN 9001 AND 9020;
INSERT INTO res_company
SELECT (jsonb_populate_record(c, '{"id": 9020, "name": "Second Company", "partner_id": 9020, "parent_path": "9020/"}')).*
  FROM res_company c WHERE id = 1;
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type)
VALUES (9001, 'rowan', 9001, 1, true, false, 'email'), (9002, 'sky', 9002, 1, true, false, 'email'),
       (9003, 'robin', 9003, 1, true, false, 'email'), (9004, 'bo', 9004, 1, true, false, 'email'),
       (9005, 'ada', 9005, 1, true, false, 'email');
INSERT INTO res_company_users_rel (cid, user_id) VALUES (1, 9001), (1, 9002), (1, 9003), (1, 9004), (1, 9005), (9020, 9002);
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, u.id FROM ir_model_data d, res_users u
 WHERE d.module = 'base' AND (d.name = 'group_user' AND u.id IN (9001, 9002, 9003, 9004)
        OR d.name = 'group_system' AND u.id = 9005);  -- an administrator has the user group by implication

-- Who had Enterprise's own user groups: strip.sql, section 3.
CREATE TABLE oom_enterprise.e_res_groups_users_rel (uid int, gid int, group_name text);
INSERT INTO oom_enterprise.e_res_groups_users_rel VALUES 
 (9003, 8101, 'documents.group_documents_user'), (9004, 8102, 'documents.group_documents_manager'),
 (9003, 8103, 'sign.group_sign_user');
SELECT oom_enterprise.keep('res_groups_users_rel', 'pairs');

CREATE TABLE oom_enterprise.e_documents_tag (id int, name jsonb, color int, sequence int, tooltip jsonb,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_documents_tag VALUES
 (1, '{"en_US": "To Validate", "nl_NL": "Te valideren"}', 3, 1), (2, '{"en_US": "2025"}', 4, 2);
SELECT oom_enterprise.keep('documents_tag');

CREATE TABLE oom_enterprise.e_documents_document (id int, name text, type text, folder_id int, active bool,
  owner_id int, partner_id int, company_id int, attachment_id int, res_model text, res_id int, url text,
  access_internal text, access_via_link text, document_token text, lock_uid int, sequence int,
  shortcut_document_id int, handler text, alias_id int,
  create_uid int, create_date timestamp, write_uid int, write_date timestamp);
SELECT oom_enterprise.keep('documents_document');
INSERT INTO oom_enterprise.e_documents_document
  (id, name, type, folder_id, active, owner_id, partner_id, company_id, attachment_id, res_model, res_id, url,
   access_internal, access_via_link, lock_uid, shortcut_document_id, handler, alias_id,
   create_uid, create_date, write_uid, write_date)
SELECT v.*, 9001, timestamp '2023-05-01 08:00' + v.id * interval '1 day', 9002, timestamp '2024-05-01 08:00'
FROM (VALUES
 -- folders
 (1, 'Finance', 'folder', NULL, true, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 'edit', 'none', NULL, NULL, NULL, 501),
 (2, 'Bills / 2025', 'folder', 1, true, 9002, NULL, NULL, NULL, NULL, NULL, NULL, 'view', 'view', NULL, NULL, NULL, NULL),
 (3, 'HR', 'folder', NULL, true, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 'none', 'none', NULL, NULL, NULL, NULL),
 (4, 'Holiday', 'folder', NULL, true, 9001, NULL, NULL, NULL, NULL, NULL, NULL, 'none', 'none', NULL, NULL, NULL, NULL),
 (5, 'Second', 'folder', NULL, true, NULL, NULL, 9020, NULL, NULL, NULL, NULL, 'view', 'none', NULL, NULL, NULL, NULL),
 (6, 'Old', 'folder', 1, false, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 'edit', 'none', NULL, NULL, NULL, NULL),
 (7, 'Locked room', 'folder', NULL, true, 1, NULL, NULL, NULL, NULL, NULL, NULL, 'none', 'none', NULL, NULL, NULL, NULL),
 -- files
 (20, 'invoice.txt', 'binary', 2, true, 9001, 9010, NULL, 7020, 'documents.document', 20, NULL, 'view', 'none', 9002, NULL, NULL, NULL),
 (21, 'invoice.txt', 'binary', 2, true, 9001, NULL, NULL, 7021, 'res.partner', 9010, NULL, 'view', 'none', NULL, NULL, NULL, NULL),
 (22, 'salary.txt', 'binary', 1, true, 9001, NULL, NULL, 7022, NULL, NULL, NULL, 'none', 'none', NULL, NULL, NULL, NULL),
 (23, 'Handbook', 'url', 1, true, NULL, NULL, NULL, NULL, NULL, NULL, 'docs.example.com/handbook', 'edit', 'none', NULL, NULL, NULL, NULL),
 (24, 'gone.txt', 'binary', 6, false, NULL, NULL, NULL, 7024, NULL, NULL, NULL, 'edit', 'none', NULL, NULL, NULL, NULL),
 (25, 'private.txt', 'binary', NULL, true, 9001, NULL, NULL, 7025, NULL, NULL, NULL, 'none', 'none', NULL, NULL, NULL, NULL),
 (26, 'contract.txt', 'binary', 3, true, 1, NULL, NULL, 7026, NULL, NULL, NULL, 'view', 'none', NULL, NULL, NULL, NULL),
 (27, 'Please send your ID', 'binary', 3, true, 9002, NULL, NULL, NULL, NULL, NULL, NULL, 'none', 'none', NULL, NULL, NULL, NULL),
 (28, 'Budget', 'binary', 1, true, 9002, NULL, NULL, 7028, NULL, NULL, NULL, 'edit', 'none', NULL, NULL, 'spreadsheet', NULL),
 (29, 'invoice.txt', 'binary', 1, true, 9001, NULL, NULL, NULL, NULL, NULL, NULL, 'edit', 'none', NULL, 20, NULL, NULL),
 (30, 'two.txt', 'binary', 1, true, NULL, NULL, 9020, 7030, NULL, NULL, NULL, 'edit', 'none', NULL, NULL, NULL, NULL),
 (31, 'same.txt', 'binary', 1, true, 7777, 7777, NULL, 7024, 'gone.model', 5, NULL, 'edit', 'none', NULL, NULL, NULL, NULL),
 -- a file that is the attachment of a record of another Enterprise app
 (32, 'payslip.txt', 'binary', 3, true, 9002, NULL, NULL, 7050, 'hr.payslip', 5, NULL, 'none', 'none', NULL, NULL, NULL, NULL),
 -- someone's folder, with a colleague's file they may only read
 (33, 'Shared desk', 'folder', NULL, true, 9001, NULL, NULL, NULL, NULL, NULL, NULL, 'none', 'none', NULL, NULL, NULL, NULL),
 (34, 'read-only.txt', 'binary', 33, true, 9002, NULL, NULL, 7051, NULL, NULL, NULL, 'none', 'none', NULL, NULL, NULL, NULL)
) AS v(id, name, type, folder_id, active, owner_id, partner_id, company_id, attachment_id, res_model, res_id, url,
       access_internal, access_via_link, lock_uid, shortcut_document_id, handler, alias_id);

CREATE TABLE oom_enterprise.e_document_tag_rel (documents_document_id int, documents_tag_id int);
INSERT INTO oom_enterprise.e_document_tag_rel VALUES (20, 1), (20, 2), (2, 2), (20, 99);
SELECT oom_enterprise.keep('document_tag_rel', 'pairs');
CREATE TABLE oom_enterprise.e_documents_document_res_users_rel (documents_document_id int, res_users_id int);
INSERT INTO oom_enterprise.e_documents_document_res_users_rel VALUES (2, 9001), (20, 9001), (2, 7777);
SELECT oom_enterprise.keep('documents_document_res_users_rel', 'pairs');
CREATE TABLE oom_enterprise.e_documents_access (id int, document_id int, partner_id int, role text,
  expiration_date timestamp, last_access_date timestamp);
INSERT INTO oom_enterprise.e_documents_access VALUES
 (1, 3, 9002, 'edit', NULL, NULL), (2, 3, 9001, 'view', '2020-01-01', NULL), (3, 4, 9003, 'view', NULL, NULL),
 (4, 1, 9001, NULL, NULL, '2024-01-01'), (5, 3, 9010, 'view', NULL, NULL), (6, 4, 9002, 'view', '2090-01-01', NULL),
 (9, 2, 9010, 'view', '2090-01-01', NULL), (10, 20, 9010, 'edit', '2090-01-01', NULL), (7, 33, 9002, 'edit', NULL, NULL), (8, 34, 9001, 'view', NULL, NULL);
SELECT oom_enterprise.keep('documents_access');

INSERT INTO ir_attachment (id, name, type, mimetype, file_size, checksum, db_datas, res_model, res_id, res_field, public)
SELECT i, n, 'binary', m, length(c), encode(sha1, 'hex'), c, md, r, f, p FROM (VALUES
 (7020, 'invoice.txt', 'text/plain', 'bill one'::bytea, '\x01'::bytea, 'oom:documents.document', 20, NULL, true),
 (7021, 'bill.txt', 'text/plain', 'bill two', '\x02', 'res.partner', 9010, NULL, false),
 (7022, 'salary.txt', 'text/plain', 'salary', '\x03', NULL, NULL, NULL, false),
 (7024, 'gone.txt', 'text/plain', 'gone', '\x04', 'oom:documents.document', 24, NULL, false),
 (7025, 'private.txt', 'text/plain', 'private', '\x05', 'oom:documents.document', 25, NULL, false),
 (7026, 'contract.txt', 'text/plain', 'contract', '\x06', 'oom:documents.document', 26, NULL, false),
 (7028, 'budget.json', 'application/o-spreadsheet', '{}', '\x07', 'oom:documents.document', 28, NULL, false),
 (7030, 'two.txt', 'text/plain', 'two', '\x08', 'oom:documents.document', 30, NULL, false),
 (7050, 'payslip.txt', 'text/plain', 'payslip', '\x0b', 'oom:hr.payslip', 5, NULL, false),
 (7051, 'read-only.txt', 'text/plain', 'look', '\x0c', NULL, NULL, NULL, false),
 (7040, 'invoice.txt', 'text/plain', 'bill one, first version', '\x09', 'oom:documents.document', 20, NULL, false),
 (7041, 'thumbnail', 'image/png', '\x89504e470d0a1a0a', '\x0a', 'oom:documents.document', 20, 'thumbnail', false)
) AS v(i, n, m, c, sha1, md, r, f, p);

INSERT INTO mail_message (id, model, res_id, body, message_type, author_id, date, create_uid, create_date)
VALUES (8001, 'oom:documents.document', 20, '<p>Paid?</p>', 'comment', 9002, '2024-01-05 10:00:00', 9002, '2024-01-05 10:00:00'),
       (8002, 'oom:documents.document', 3, '<p>Keep this closed</p>', 'comment', 9002, '2024-01-06 10:00:00', 9002, '2024-01-06 10:00:00');
INSERT INTO mail_alias (id, alias_name, alias_model_id, alias_defaults, alias_contact, alias_parent_thread_id)
SELECT 501, 'bills-in', id, '{}', 'everyone', 0 FROM ir_model WHERE model = 'res.partner';
SELECT setval('ir_attachment_id_seq', 9000), setval('mail_message_id_seq', 9000), setval('mail_alias_id_seq', 9000);
