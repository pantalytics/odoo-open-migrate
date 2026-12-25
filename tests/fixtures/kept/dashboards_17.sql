-- Invented demo rows of 17.0 and before: the folder says who may open a spreadsheet.
INSERT INTO ir_config_parameter (key, value) VALUES ('ir_attachment.location', 'db');
INSERT INTO res_partner (id, name, complete_name, active, autopost_bills, commercial_partner_id, type)
SELECT i, n, n, true, 'ask', i, 'contact' FROM (VALUES (901, 'Olga Owner'), (902, 'Uma User'), (903, 'Mo Manager'), (904, 'Hal Hr'), (905, 'Nia Nobody'), (906, 'Bea Branch')) v(i, n);
-- 906 works for another company, whose folders are 6 and, in it, 7
INSERT INTO res_partner (id, name, complete_name, active, autopost_bills, commercial_partner_id, type) VALUES (910, 'Branch', 'Branch', true, 'ask', 910, 'contact');
CREATE TEMP TABLE branch AS SELECT * FROM res_company WHERE id = 1;
UPDATE branch SET id = 902, name = 'Branch', partner_id = 910, parent_path = '902/';
INSERT INTO res_company SELECT * FROM branch;
INSERT INTO res_users (id, login, password, company_id, partner_id, active, share, notification_type)
SELECT id, lower(split_part(name, ' ', 1)), 'x', CASE id WHEN 906 THEN 902 ELSE 1 END, id, true, false, 'email' FROM res_partner WHERE id BETWEEN 901 AND 906;
INSERT INTO res_company_users_rel (cid, user_id) SELECT CASE i WHEN 906 THEN 902 ELSE 1 END, i FROM generate_series(901, 906) i;
INSERT INTO res_groups_users_rel (gid, uid) SELECT d.res_id, i FROM ir_model_data d, generate_series(901, 906) i WHERE d.module = 'base' AND d.name = 'group_user';
-- 904 has a group of Community, 77 is one of an Enterprise app, 70 and 71 are those of Documents
INSERT INTO res_groups_users_rel (gid, uid) SELECT d.res_id, 904 FROM ir_model_data d WHERE d.module = 'account' AND d.name = 'group_account_invoice';
CREATE TABLE oom_enterprise.e_res_groups_users_rel AS SELECT * FROM (VALUES
  (901, 70, 'documents.group_documents_user'), (902, 70, 'documents.group_documents_user'), (903, 70, 'documents.group_documents_user'),
  (906, 70, 'documents.group_documents_user'), (903, 71, 'documents.group_documents_manager'), (902, 77, 'planning.group_planning_user')) v(uid, gid, group_name);
SELECT oom_enterprise.keep('res_groups_users_rel');
CREATE TABLE oom_enterprise.e_documents_folder AS SELECT * FROM (VALUES
  (1, '{"en_US": "Open"}'::jsonb, false, false, NULL::int, NULL::int), (2, '{"en_US": "Finance"}', false, false, NULL, 1), (3, '{"en_US": "Own only"}', true, false, NULL, 1),
  (4, '{"en_US": "Own changes"}', false, true, NULL, 1), (5, '{"en_US": "Unknown"}', false, false, NULL, 1), (6, '{"en_US": "Branch"}', false, false, NULL, 902),
  (7, '{"en_US": "In branch"}', false, false, 6, NULL)) v(id, name, user_specific, user_specific_write, parent_folder_id, company_id);
SELECT oom_enterprise.keep('documents_folder');
CREATE TABLE oom_enterprise.e_documents_folder_res_groups_rel AS SELECT 2 AS documents_folder_id, 77 AS res_groups_id
  UNION ALL SELECT 3, 71 UNION ALL SELECT 4, 70 UNION ALL SELECT 5, 88;
SELECT oom_enterprise.keep('documents_folder_res_groups_rel');
CREATE TABLE oom_enterprise.e_documents_folder_read_groups AS SELECT 2 AS documents_folder_id, d.res_id AS res_groups_id FROM ir_model_data d
  WHERE d.module = 'account' AND d.name = 'group_account_invoice' UNION ALL SELECT 3, 70;
SELECT oom_enterprise.keep('documents_folder_read_groups');
INSERT INTO ir_attachment (id, name, type, res_model, res_id, db_datas, mimetype)
SELECT 9000 + i, 'x', 'binary', 'oom:documents.document', i, convert_to('{"version": 1, "sheets": [{"id": "s1", "name": "Plan", "cells": {"A1": {"content": "Old"}}}]}', 'UTF8'), 'application/json' FROM generate_series(1, 7) i;
CREATE TABLE oom_enterprise.e_documents_document AS
  SELECT i AS id, 'Sheet ' || i AS name, 'spreadsheet' AS handler, i AS folder_id, 9000 + i AS attachment_id, 901 AS owner_id, true AS active, CASE WHEN i < 6 THEN 1 END AS company_id FROM generate_series(1, 7) i;
SELECT oom_enterprise.keep('documents_document');
-- changes without the column that names them: the load goes on, with a note
CREATE TABLE oom_enterprise.e_spreadsheet_revision AS SELECT 1 AS id, 'documents.document' AS res_model, 1 AS res_id, '[]' AS commands, NULL::int AS parent_revision_id;
SELECT oom_enterprise.keep('spreadsheet_revision');
CREATE TABLE IF NOT EXISTS oom_enterprise.off (name text PRIMARY KEY);
SELECT setval(pg_get_serial_sequence(t, 'id'), 100000) FROM unnest(ARRAY['res_partner', 'res_users', 'ir_attachment']) t;
