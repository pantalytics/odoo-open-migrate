-- A small Enterprise Sign of 19.0, as strip.sql leaves it. Every name is invented.
INSERT INTO res_partner (id, name, email, active, type, is_company, commercial_partner_id, complete_name)
VALUES (9001, 'Rowan Clerk', 'rowan@sign.example.com', true, 'contact', false, 9001, 'Rowan Clerk'),
       (9002, 'Sky Lead', 'sky@sign.example.com', true, 'contact', false, 9002, 'Sky Lead'),
       (9010, 'Windmill Bakery', 'office@windmill.example.com', true, 'contact', true, 9010, 'Windmill Bakery'),
       (9011, 'Kim Baker', 'kim@windmill.example.com', true, 'contact', false, 9011, 'Kim Baker');
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type)
VALUES (9001, 'rowan', 9001, 1, true, false, 'email'), (9002, 'sky', 9002, 1, true, false, 'email');
INSERT INTO res_company_users_rel (cid, user_id) VALUES (1, 9001), (1, 9002);
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, u.id FROM ir_model_data d, res_users u
 WHERE d.module = 'base' AND d.name = 'group_user' AND u.id IN (9001, 9002);

-- Sky managed Sign, Rowan used it, Lee works here without it.
INSERT INTO res_partner (id, name, email, active, type, is_company, commercial_partner_id, complete_name)
VALUES (9003, 'Lee Clerk', 'lee@sign.example.com', true, 'contact', false, 9003, 'Lee Clerk');
INSERT INTO res_users (id, login, partner_id, company_id, active, share, notification_type) VALUES (9003, 'lee', 9003, 1, true, false, 'email');
INSERT INTO res_company_users_rel (cid, user_id) VALUES (1, 9003);
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, 9003 FROM ir_model_data d WHERE d.module = 'base' AND d.name = 'group_user';
CREATE TABLE oom_enterprise.e_res_groups_users_rel (uid int, gid int, group_name text);
INSERT INTO oom_enterprise.e_res_groups_users_rel VALUES
 (9001, 801, 'sign.group_sign_user'), (9002, 802, 'sign.group_sign_manager'), (9003, 803, 'sign.group_unknown');
SELECT oom_enterprise.keep('res_groups_users_rel', 'pairs');

CREATE TABLE oom_enterprise.e_sign_template_tag (id int, name jsonb, color int);
INSERT INTO oom_enterprise.e_sign_template_tag VALUES (1, '{"en_US": "HR", "nl_NL": "Personeel"}', 2), (2, '{"en_US": "NDA"}', 0);
SELECT oom_enterprise.keep('sign_template_tag');
CREATE TABLE oom_enterprise.e_sign_item_role (id int, name jsonb, sequence int, auth_method text);
INSERT INTO oom_enterprise.e_sign_item_role VALUES (1, '{"en_US": "Customer"}', 1, NULL), (2, '{"en_US": "Landlord"}', 2, 'sms');
SELECT oom_enterprise.keep('sign_item_role');
CREATE TABLE oom_enterprise.e_sign_item_type (id int, name jsonb, item_type text, auto_field text, placeholder jsonb);
INSERT INTO oom_enterprise.e_sign_item_type VALUES
 (1, '{"en_US": "Signature"}', 'signature', NULL, NULL), (2, '{"en_US": "Name"}', 'text', 'name', '{"en_US": "Name"}'),
 (3, '{"en_US": "Date"}', 'text', NULL, NULL), (4, '{"en_US": "Selection"}', 'selection', NULL, NULL),
 (5, '{"en_US": "Checkbox"}', 'checkbox', NULL, NULL), (7, '{"en_US": "Radio"}', 'radio', NULL, NULL), (8, '{"en_US": "Initials"}', 'initial', NULL, NULL), (6, '{"en_US": "IBAN"}', 'text', NULL, '{"en_US": "Your IBAN"}');
SELECT oom_enterprise.keep('sign_item_type');
CREATE TABLE oom_enterprise.e_sign_item_option (id int, value text);
INSERT INTO oom_enterprise.e_sign_item_option VALUES (1, 'Monthly'), (2, 'Yearly');
SELECT oom_enterprise.keep('sign_item_option');
CREATE TABLE oom_enterprise.e_sign_item_option_rel (sign_item_id int, sign_item_option_id int);
INSERT INTO oom_enterprise.e_sign_item_option_rel VALUES (4, 1), (4, 2);
SELECT oom_enterprise.keep('sign_item_option_rel', 'pairs');

CREATE TABLE oom_enterprise.e_sign_template (id int, name text, active bool, user_id int, color int, model_id int, message text,
  signature_request_validity int, redirect_url text, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_sign_template VALUES
 (1, 'Lease.pdf', true, 9001, 0, NULL, '<p>Please read page 2.</p>', 60, 'https://example.com/thanks', 9001, '2023-03-01 09:00', 9001, '2023-03-02 09:00'),
 (2, 'Two parts', true, 9002, 0, NULL, NULL, 0, 'javascript:x', 9002, '2023-04-01 09:00', 9002, '2023-04-01 09:00'),
 (3, 'Empty', true, 9002, 0, NULL, NULL, 0, NULL, 9002, '2023-04-01 09:00', 9002, '2023-04-01 09:00');
SELECT oom_enterprise.keep('sign_template');
CREATE TABLE oom_enterprise.e_sign_document (id int, template_id int, attachment_id int, sequence int, num_pages int);
INSERT INTO oom_enterprise.e_sign_document VALUES (1, 1, 7001, 1, 2), (2, 2, 7002, 2, 1), (3, 2, 7003, 1, 2);
SELECT oom_enterprise.keep('sign_document');
CREATE TABLE oom_enterprise.e_sign_item (id int, document_id int, type_id int, responsible_id int, required bool, page int,
  "posX" float, "posY" float, width float, height float, name jsonb, of_set int);
INSERT INTO oom_enterprise.e_sign_item VALUES
 (1, 1, 1, 1, true, 2, 0.1, 0.8, 0.2, 0.05, NULL, NULL), (2, 1, 2, 1, true, 2, 0.4, 0.8, 0.2, 0.02, NULL, NULL),
 (3, 1, 3, 2, true, 2, 0.7, 0.8, 0.2, 0.02, NULL, NULL), (4, 1, 4, 1, false, 1, 0.1, 0.1, 0.2, 0.02, NULL, NULL),
 (5, 2, 6, 1, true, 1, 0.1, 0.5, 0.2, 0.02, NULL, NULL), (6, 3, 1, 2, true, 1, 0.1, 0.5, 0.2, 0.05, NULL, NULL),
 (7, 3, 7, 2, false, 1, 0.1, 0.6, 0.02, 0.02, NULL, 5), (8, 3, 7, 2, false, 1, 0.1, 0.7, 0.02, 0.02, NULL, 5),
 (9, 3, 7, 2, false, 1, 0.1, 0.8, 0.02, 0.02, NULL, 6), (10, 3, 8, 2, true, 1, 0.8, 0.9, 0.1, 0.02, NULL, NULL);
INSERT INTO oom_enterprise.fields VALUES
 ('sign.item', 'of_set', 'many2one', 'sign.item.radio.set', 'Set', 'base', NULL, NULL, NULL),
 ('sign.request', 'copy_ids', 'many2many', 'res.partner', 'Copy to', 'base', 'sign_copy_rel', 'r', 'p');
CREATE TABLE oom_enterprise.e_sign_copy_rel (r int, p int);
INSERT INTO oom_enterprise.e_sign_copy_rel VALUES (2, 9010), (2, 7777);
SELECT oom_enterprise.keep('sign_copy_rel', 'pairs');
SELECT oom_enterprise.keep('sign_item');
CREATE TABLE oom_enterprise.e_sign_template_authorized_users_rel (sign_template_id int, res_users_id int);
INSERT INTO oom_enterprise.e_sign_template_authorized_users_rel VALUES (1, 9002);
SELECT oom_enterprise.keep('sign_template_authorized_users_rel', 'pairs');
CREATE TABLE oom_enterprise.e_sign_template_sign_template_tag_rel (sign_template_id int, sign_template_tag_id int);
INSERT INTO oom_enterprise.e_sign_template_sign_template_tag_rel VALUES (1, 1);
SELECT oom_enterprise.keep('sign_template_sign_template_tag_rel', 'pairs');

CREATE TABLE oom_enterprise.e_sign_request (id int, reference text, subject text, reference_doc text, template_id int, state text,
  active bool, completion_date date, communication_company_id int, validity date, reminder int, reminder_enabled bool,
  message text, access_token text, create_uid int, create_date timestamp, write_uid int, write_date timestamp);
INSERT INTO oom_enterprise.e_sign_request VALUES
 (1, 'Lease Kim', 'Signature Request', 'res.partner,9010', 1, 'signed', true, '2024-02-03', 1, NULL, 0, false, '<p>Hi</p>', 'x', 9001, '2024-02-01 10:00', 9001, '2024-02-03 11:30'),
 (2, 'Waiting.pdf', 'Signature Request', NULL, 1, 'sent', true, NULL, 1, '2099-01-01', 7, true, NULL, 'x', 9001, '2025-02-01 10:00', 9001, '2025-02-01 10:00'),
 (3, 'Stopped', NULL, 'gone.model,3', 1, 'canceled', true, NULL, 1, NULL, 0, false, NULL, 'x', 9002, '2024-05-01 10:00', 9002, '2024-05-01 10:00'),
 (4, 'Public', NULL, NULL, 1, 'shared', true, NULL, 1, NULL, 0, false, NULL, 'x', 9002, '2024-05-01 10:00', 9002, '2024-05-01 10:00'),
 (5, 'Lost', NULL, NULL, 2, 'signed', true, '2022-02-03', 1, NULL, 0, false, NULL, 'x', 7777, '2022-02-01 10:00', 7777, '2022-02-03 11:30');
SELECT oom_enterprise.keep('sign_request');
CREATE TABLE oom_enterprise.e_sign_request_item (id int, sign_request_id int, partner_id int, role_id int, state text, signing_date date,
  signer_email text, latitude float, longitude float, sms_number text);
INSERT INTO oom_enterprise.e_sign_request_item VALUES
 (1, 1, 9011, 1, 'completed', '2024-02-02', 'kim@old.example.com', 52.1, 4.3, NULL), (2, 1, 9002, 2, 'completed', '2024-02-03', 'sky@sign.example.com', 0, 0, '+31600000000'),
 (3, 2, 9011, 1, 'completed', '2025-02-02', 'kim@windmill.example.com', 0, 0, NULL), (4, 2, 9002, 2, 'sent', NULL, 'sky@sign.example.com', 0, 0, NULL),
 (5, 3, 9011, 1, 'canceled', NULL, 'kim@windmill.example.com', 0, 0, NULL),
 (6, 5, 7777, 1, 'completed', '2022-02-03', 'left@example.com', 0, 0, NULL);
SELECT oom_enterprise.keep('sign_request_item');
CREATE TABLE oom_enterprise.e_sign_request_sign_template_tag_rel (sign_request_id int, sign_template_tag_id int);
INSERT INTO oom_enterprise.e_sign_request_sign_template_tag_rel VALUES (1, 2);
SELECT oom_enterprise.keep('sign_request_sign_template_tag_rel', 'pairs');
CREATE TABLE oom_enterprise.e_sign_log (id int, sign_request_id int, sign_request_item_id int, user_id int, partner_id int, log_date timestamp,
  action text, ip text, latitude float, longitude float, log_hash text, request_state text);
INSERT INTO oom_enterprise.e_sign_log VALUES
 (1, 1, NULL, 9001, 9001, '2024-02-01 10:00', 'create', '192.0.2.1', 0, 0, 'h1', 'sent'),
 (2, 1, 1, 9001, 9011, '2024-02-02 08:15', 'open', '192.0.2.9', 52.1, 4.3, 'h2', 'sent'),
 (3, 1, 1, NULL, 9011, '2024-02-02 08:17:05', 'sign', '192.0.2.9', 52.1, 4.3, 'h3', 'sent'),
 (4, 1, 2, 9002, 9002, '2024-02-03 11:30', 'sign', '192.0.2.2', 0, 0, 'h4', 'signed'),
 (5, 2, 3, NULL, 9011, '2025-02-02 08:17', 'sign', '192.0.2.9', 0, 0, 'h5', 'sent'),
 (6, 3, NULL, 9002, 9002, '2024-05-02 08:17', 'cancel', '192.0.2.2', 0, 0, 'h6', 'canceled');
SELECT oom_enterprise.keep('sign_log');
CREATE TABLE oom_enterprise.e_sign_completed_document (id int, sign_request_id int, document_id int);
INSERT INTO oom_enterprise.e_sign_completed_document VALUES (1, 1, 1);
SELECT oom_enterprise.keep('sign_completed_document');
CREATE TABLE oom_enterprise.e_sign_request_completed_document_rel (sign_request_id int, ir_attachment_id int);
INSERT INTO oom_enterprise.e_sign_request_completed_document_rel VALUES (1, 7011), (1, 7012);
SELECT oom_enterprise.keep('sign_request_completed_document_rel', 'pairs');

INSERT INTO ir_attachment (id, name, type, mimetype, file_size, checksum, db_datas, res_model, res_id, res_field, public)
SELECT i, n, 'binary', 'application/pdf', length(c), sha1c, c, m, r, f, false FROM (VALUES
 (7001, 'Lease.pdf', '\x255044462d312e330a25e2e3cfd30a312030206f626a0a3c3c0a2f50726f647563657220287079706466290a3e3e0a656e646f626a0a322030206f626a0a3c3c0a2f54797065202f50616765730a2f436f756e7420320a2f4b696473205b203420302052203520302052205d0a3e3e0a656e646f626a0a332030206f626a0a3c3c0a2f54797065202f436174616c6f670a2f50616765732032203020520a3e3e0a656e646f626a0a342030206f626a0a3c3c0a2f54797065202f506167650a2f5265736f7572636573203c3c0a3e3e0a2f4d65646961426f78205b20302e3020302e302035393520383432205d0a2f506172656e742032203020520a3e3e0a656e646f626a0a352030206f626a0a3c3c0a2f54797065202f506167650a2f5265736f7572636573203c3c0a3e3e0a2f4d65646961426f78205b20302e3020302e302035393520383432205d0a2f506172656e742032203020520a3e3e0a656e646f626a0a787265660a3020360a303030303030303030302036353533352066200a30303030303030303135203030303030206e200a30303030303030303534203030303030206e200a30303030303030313139203030303030206e200a30303030303030313638203030303030206e200a30303030303030323632203030303030206e200a747261696c65720a3c3c0a2f53697a6520360a2f526f6f742033203020520a2f496e666f2031203020520a3e3e0a7374617274787265660a3335360a2525454f460a'::bytea, 'a1', 'oom:sign.document', 1, NULL),
 (7002, 'second.pdf', '\x255044462d312e330a25e2e3cfd30a312030206f626a0a3c3c0a2f50726f647563657220287079706466290a3e3e0a656e646f626a0a322030206f626a0a3c3c0a2f54797065202f50616765730a2f436f756e7420310a2f4b696473205b203420302052205d0a3e3e0a656e646f626a0a332030206f626a0a3c3c0a2f54797065202f436174616c6f670a2f50616765732032203020520a3e3e0a656e646f626a0a342030206f626a0a3c3c0a2f54797065202f506167650a2f5265736f7572636573203c3c0a3e3e0a2f4d65646961426f78205b20302e3020302e302035393520383432205d0a2f506172656e742032203020520a3e3e0a656e646f626a0a787265660a3020350a303030303030303030302036353533352066200a30303030303030303135203030303030206e200a30303030303030303534203030303030206e200a30303030303030313133203030303030206e200a30303030303030313632203030303030206e200a747261696c65720a3c3c0a2f53697a6520350a2f526f6f742033203020520a2f496e666f2031203020520a3e3e0a7374617274787265660a3235360a2525454f460a', 'a2', NULL, NULL, NULL),
 (7003, 'first.pdf', '\x255044462d312e330a25e2e3cfd30a312030206f626a0a3c3c0a2f50726f647563657220287079706466290a3e3e0a656e646f626a0a322030206f626a0a3c3c0a2f54797065202f50616765730a2f436f756e7420320a2f4b696473205b203420302052203520302052205d0a3e3e0a656e646f626a0a332030206f626a0a3c3c0a2f54797065202f436174616c6f670a2f50616765732032203020520a3e3e0a656e646f626a0a342030206f626a0a3c3c0a2f54797065202f506167650a2f5265736f7572636573203c3c0a3e3e0a2f4d65646961426f78205b20302e3020302e302035393520383432205d0a2f506172656e742032203020520a3e3e0a656e646f626a0a352030206f626a0a3c3c0a2f54797065202f506167650a2f5265736f7572636573203c3c0a3e3e0a2f4d65646961426f78205b20302e3020302e302035393520383432205d0a2f506172656e742032203020520a3e3e0a656e646f626a0a787265660a3020360a303030303030303030302036353533352066200a30303030303030303135203030303030206e200a30303030303030303534203030303030206e200a30303030303030313139203030303030206e200a30303030303030313638203030303030206e200a30303030303030323632203030303030206e200a747261696c65720a3c3c0a2f53697a6520360a2f526f6f742033203020520a2f496e666f2031203020520a3e3e0a7374617274787265660a3335360a2525454f460a', 'a3', 'res.partner', 9010, NULL),
 (7010, 'file', '\x255044462d312e330a25e2e3cfd30a312030206f626a0a3c3c0a2f50726f647563657220287079706466290a3e3e0a656e646f626a0a322030206f626a0a3c3c0a2f54797065202f50616765730a2f436f756e7420330a2f4b696473205b203420302052203520302052203620302052205d0a3e3e0a656e646f626a0a332030206f626a0a3c3c0a2f54797065202f436174616c6f670a2f50616765732032203020520a3e3e0a656e646f626a0a342030206f626a0a3c3c0a2f54797065202f506167650a2f5265736f7572636573203c3c0a3e3e0a2f4d65646961426f78205b20302e3020302e302035393520383432205d0a2f506172656e742032203020520a3e3e0a656e646f626a0a352030206f626a0a3c3c0a2f54797065202f506167650a2f5265736f7572636573203c3c0a3e3e0a2f4d65646961426f78205b20302e3020302e302035393520383432205d0a2f506172656e742032203020520a3e3e0a656e646f626a0a362030206f626a0a3c3c0a2f54797065202f506167650a2f5265736f7572636573203c3c0a3e3e0a2f4d65646961426f78205b20302e3020302e302035393520383432205d0a2f506172656e742032203020520a3e3e0a656e646f626a0a787265660a3020370a303030303030303030302036353533352066200a30303030303030303135203030303030206e200a30303030303030303534203030303030206e200a30303030303030313235203030303030206e200a30303030303030313734203030303030206e200a30303030303030323638203030303030206e200a30303030303030333632203030303030206e200a747261696c65720a3c3c0a2f53697a6520370a2f526f6f742033203020520a2f496e666f2031203020520a3e3e0a7374617274787265660a3435360a2525454f460a', 'done', 'oom:sign.completed.document', 1, 'file'),
 (7011, 'Lease Kim.pdf', '\x255044462d312e330a25e2e3cfd30a312030206f626a0a3c3c0a2f50726f647563657220287079706466290a3e3e0a656e646f626a0a322030206f626a0a3c3c0a2f54797065202f50616765730a2f436f756e7420330a2f4b696473205b203420302052203520302052203620302052205d0a3e3e0a656e646f626a0a332030206f626a0a3c3c0a2f54797065202f436174616c6f670a2f50616765732032203020520a3e3e0a656e646f626a0a342030206f626a0a3c3c0a2f54797065202f506167650a2f5265736f7572636573203c3c0a3e3e0a2f4d65646961426f78205b20302e3020302e302035393520383432205d0a2f506172656e742032203020520a3e3e0a656e646f626a0a352030206f626a0a3c3c0a2f54797065202f506167650a2f5265736f7572636573203c3c0a3e3e0a2f4d65646961426f78205b20302e3020302e302035393520383432205d0a2f506172656e742032203020520a3e3e0a656e646f626a0a362030206f626a0a3c3c0a2f54797065202f506167650a2f5265736f7572636573203c3c0a3e3e0a2f4d65646961426f78205b20302e3020302e302035393520383432205d0a2f506172656e742032203020520a3e3e0a656e646f626a0a787265660a3020370a303030303030303030302036353533352066200a30303030303030303135203030303030206e200a30303030303030303534203030303030206e200a30303030303030313235203030303030206e200a30303030303030313734203030303030206e200a30303030303030323638203030303030206e200a30303030303030333632203030303030206e200a747261696c65720a3c3c0a2f53697a6520370a2f526f6f742033203020520a2f496e666f2031203020520a3e3e0a7374617274787265660a3435360a2525454f460a', 'done', 'oom:sign.request', 1, NULL),
 (7012, 'Certificate of completion - 2024-02-03.pdf', '\x255044462d312e330a25e2e3cfd30a312030206f626a0a3c3c0a2f50726f647563657220287079706466290a3e3e0a656e646f626a0a322030206f626a0a3c3c0a2f54797065202f50616765730a2f436f756e7420310a2f4b696473205b203420302052205d0a3e3e0a656e646f626a0a332030206f626a0a3c3c0a2f54797065202f436174616c6f670a2f50616765732032203020520a3e3e0a656e646f626a0a342030206f626a0a3c3c0a2f54797065202f506167650a2f5265736f7572636573203c3c0a3e3e0a2f4d65646961426f78205b20302e3020302e302035393520383432205d0a2f506172656e742032203020520a3e3e0a656e646f626a0a787265660a3020350a303030303030303030302036353533352066200a30303030303030303135203030303030206e200a30303030303030303534203030303030206e200a30303030303030313133203030303030206e200a30303030303030313632203030303030206e200a747261696c65720a3c3c0a2f53697a6520350a2f526f6f742033203020520a2f496e666f2031203020520a3e3e0a7374617274787265660a3235360a2525454f460a', 'cert', 'oom:sign.request', 1, NULL)
) AS v(i, n, c, sha1c, m, r, f);
INSERT INTO mail_message (id, model, res_id, body, message_type, author_id, date, create_uid, create_date)
VALUES (8001, 'oom:sign.request', 1, '<p>Everybody has signed.</p>', 'comment', 9001, '2024-02-03 11:31', 9001, '2024-02-03 11:31');
INSERT INTO mail_followers (id, res_model, res_id, partner_id) VALUES (8001, 'oom:sign.request', 1, 9010);
UPDATE ir_attachment SET access_token = 'old-link' WHERE id IN (7011, 7012);
SELECT setval('ir_attachment_id_seq', 9000), setval('mail_message_id_seq', 9000), setval('mail_followers_id_seq', 9000);
