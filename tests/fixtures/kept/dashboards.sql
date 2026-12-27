-- Invented demo rows. The changes are in the message format of o-spreadsheet, the open engine.
-- every step of the test has its own container: keep files in the database, where the next one sees them
INSERT INTO ir_config_parameter (key, value) VALUES ('ir_attachment.location', 'db');
CREATE FUNCTION pg_temp.book(cell text, revision text) RETURNS text LANGUAGE sql AS
  $$ SELECT json_build_object('version', 1, 'revisionId', revision, 'sheets', json_build_array(json_build_object('id', 's1', 'name', 'Plan',
     'cells', json_build_object('A1', json_build_object('content', cell), 'A2', json_build_object('content', '=2+3')))))::text $$;
CREATE FUNCTION pg_temp.change(row_nr int, content text) RETURNS text LANGUAGE sql AS
  $$ SELECT json_build_object('type', 'REMOTE_REVISION', 'version', 1, 'clientId', 'x', 'commands', json_build_array(
     json_build_object('type', 'UPDATE_CELL', 'sheetId', 's1', 'col', 1, 'row', row_nr, 'content', content)))::text $$;
CREATE FUNCTION pg_temp.chart() RETURNS text LANGUAGE sql AS
  $$ SELECT '{"type": "REMOTE_REVISION", "version": 1, "commands": [{"type": "CREATE_CHART", "sheetId": "s1", "figureId": "c1", "chartId": "c1",
     "col": 0, "row": 0, "offset": {"x": 0, "y": 0}, "size": {"width": 300, "height": 200}, "definition": {"type": "odoo_bar", "title": {"text": "Contacts"},
     "background": "#FFFFFF", "legendPosition": "top", "verticalAxisPosition": "left", "stacked": false, "dataSets": [{"backgroundColor": "#AA0000", "label": "Ours"}],
     "metaData": {"groupBy": ["country_id"], "measure": "__count", "order": null, "resModel": "res.partner"}, "searchParams": {"comparison": null, "context": {}, "domain": [], "groupBy": [], "orderBy": []}}}]}' $$;

INSERT INTO res_partner (id, name, complete_name, active, autopost_bills, commercial_partner_id, type) VALUES
  (901, 'Ada Reader', 'Ada Reader', true, 'ask', 901, 'contact'), (902, 'Bo Writer', 'Bo Writer', true, 'ask', 902, 'contact');
INSERT INTO res_users (id, login, password, company_id, partner_id, active, share, notification_type)
SELECT id, lower(split_part(name, ' ', 1)), lower(split_part(name, ' ', 1)), 1, id, true, false, 'email' FROM res_partner WHERE id IN (901, 902);
INSERT INTO res_company_users_rel (cid, user_id) VALUES (1, 901), (1, 902);
INSERT INTO res_groups_users_rel (gid, uid) SELECT d.res_id, u FROM ir_model_data d, unnest(ARRAY[901, 902]) u WHERE d.module = 'base' AND d.name = 'group_user';

-- 901 someone's own, 902 of Odoo and changed, 903 of Odoo and as it came, 904 of an Enterprise
-- module and changed (strip_records.py left it, its user group is gone), 905 with a change nobody can make,
-- 906 with one that asks for two billion rows and a sheet with a name that means something in JavaScript, 907 comes after it
INSERT INTO spreadsheet_dashboard_group (id, name) VALUES (901, '{"en_US": "Shop floor"}');
INSERT INTO spreadsheet_dashboard (id, name, dashboard_group_id, sequence, is_published, active)
SELECT i, jsonb_build_object('en_US', n), 901, i, true, true FROM (VALUES (901, 'Our week'), (902, 'Stock of Odoo'), (903, 'Untouched'), (904, 'Of Enterprise'), (905, 'Half way'), (906, 'Billions'), (907, 'After it')) v(i, n);
INSERT INTO res_groups_spreadsheet_dashboard_rel (spreadsheet_dashboard_id, res_groups_id)
SELECT i, d.res_id FROM unnest(ARRAY[901, 902, 903, 905, 906, 907]) i, ir_model_data d WHERE d.module = 'base' AND d.name = 'group_user';
INSERT INTO ir_model_data (module, name, model, res_id, noupdate) VALUES
  ('spreadsheet_dashboard', 'demo_stock', 'spreadsheet.dashboard', 902, false), ('spreadsheet_dashboard', 'demo_untouched', 'spreadsheet.dashboard', 903, false),
  ('spreadsheet_dashboard_planning', 'dashboard_planning', 'spreadsheet.dashboard', 904, false);
INSERT INTO ir_attachment (id, name, type, res_model, res_id, res_field, db_datas, mimetype)
SELECT i, 'x', 'binary', m, r, f, convert_to(pg_temp.book(c, v), 'UTF8'), 'application/json' FROM (VALUES
  (9001, 'spreadsheet.dashboard', 901, 'spreadsheet_binary_data', 'first', 'START_REVISION'),
  (9002, 'spreadsheet.dashboard', 901, 'spreadsheet_snapshot', 'saved', 'r2'),
  (9003, 'spreadsheet.dashboard', 902, 'spreadsheet_binary_data', 'of Odoo', 'START_REVISION'),
  (9004, 'spreadsheet.dashboard', 903, 'spreadsheet_binary_data', 'of Odoo', 'START_REVISION'),
  (9005, 'spreadsheet.dashboard', 904, 'spreadsheet_binary_data', 'as it came', 'START_REVISION'),
  (9006, 'spreadsheet.dashboard', 905, 'spreadsheet_binary_data', 'first', 'START_REVISION'),
  (9007, 'spreadsheet.dashboard', 906, 'spreadsheet_binary_data', 'first', 'START_REVISION'),
  (9008, 'spreadsheet.dashboard', 907, 'spreadsheet_binary_data', 'first', 'START_REVISION'),
  (9011, 'oom:documents.document', 12, NULL, 'Budget', 'START_REVISION'),
  (9012, 'oom:documents.document', 13, NULL, 'Old list', 'START_REVISION'),
  (9013, 'oom:documents.document', 13, 'spreadsheet_snapshot', 'New list', 's9'),
  (9021, 'oom:spreadsheet.template', 1, 'spreadsheet_binary_data', 'Quote sheet', 'START_REVISION'),
  (9022, 'oom:spreadsheet.template', 2, 'spreadsheet_binary_data', 'Shipped', 'START_REVISION')) x(i, m, r, f, c, v);
INSERT INTO ir_attachment (id, name, type, res_model, res_id, db_datas, mimetype) VALUES
  (9031, 'photo.png', 'binary', 'oom:documents.document', 12, '\x89', 'image/png');

CREATE TABLE oom_enterprise.e_spreadsheet_revision AS SELECT * FROM (VALUES
  (1, 'spreadsheet.dashboard', 901, 'r1', NULL::int, pg_temp.change(0, 'one')), (2, 'spreadsheet.dashboard', 901, 'r2', 1, pg_temp.change(1, 'two')),
  (3, 'spreadsheet.dashboard', 901, 'r3', 2, pg_temp.change(2, 'three')), (4, 'spreadsheet.dashboard', 902, 'q1', NULL, pg_temp.change(0, 'changed')),
  (5, 'documents.document', 12, 'd1', NULL, pg_temp.change(0, '1200')), (6, 'documents.document', 12, 'd2', 5, pg_temp.change(1, '=B1*2')),
  (7, 'documents.document', 13, 'z1', NULL, pg_temp.change(0, 'of another history')),
  -- only the commands; then a change taken back; then one that names a change that is not there
  (8, 'spreadsheet.dashboard', 904, 'e1', NULL, (pg_temp.change(0, 'ours')::json -> 'commands')::text), (9, 'spreadsheet.dashboard', 904, 'e2', 8, pg_temp.change(1, 'a mistake')),
  (14, 'spreadsheet.dashboard', 904, 'e4', 10, pg_temp.chart()),
  (10, 'spreadsheet.dashboard', 904, 'e3', 9, '{"type": "REVISION_UNDONE", "version": 1, "undoneRevisionId": "e2"}'),
  (11, 'spreadsheet.dashboard', 905, 'f1', NULL, pg_temp.change(0, 'good')), (12, 'spreadsheet.dashboard', 905, 'f2', 11, '{"type": "REVISION_UNDONE", "version": 1, "undoneRevisionId": "nowhere"}'),
  (13, 'spreadsheet.dashboard', 905, 'f3', 12, pg_temp.change(1, 'after the bad one')),
  (15, 'spreadsheet.dashboard', 906, 'g1', NULL, '{"type": "REMOTE_REVISION", "version": 1, "commands": [{"type": "CREATE_SHEET", "sheetId": "__proto__", "name": "P", "position": 1}]}'),
  (16, 'spreadsheet.dashboard', 906, 'g2', 15, '{"type": "REMOTE_REVISION", "version": 1, "commands": [{"type": "ADD_COLUMNS_ROWS", "sheetId": "s1", "sheetName": "Plan", "dimension": "ROW", "base": 0, "quantity": 2000000000, "position": "after"}]}'),
  (17, 'spreadsheet.dashboard', 907, 'h1', NULL, pg_temp.change(0, 'as always'))) v(id, res_model, res_id, revision_uuid, parent_revision_id, commands);
SELECT oom_enterprise.keep('spreadsheet_revision');
CREATE TABLE oom_enterprise.e_documents_document AS SELECT v.*, 1 AS company_id, 902 AS create_uid, '2024-04-05 06:07'::timestamp AS create_date FROM (VALUES
  (1, 'Finance', 'folder', NULL, NULL::int, NULL::int, NULL::int, 'none', true, NULL::int), (12, 'Budget 2025', 'binary', 'spreadsheet', 1, 9011, 902, 'none', true, NULL),
  (13, 'Price list', 'binary', 'spreadsheet', NULL, 9012, 777, 'view', true, NULL), (14, 'Nothing in it', 'binary', 'spreadsheet', 1, NULL, 902, 'edit', true, NULL),
  (15, 'A bill', 'binary', NULL, 1, NULL, 902, 'edit', true, NULL)) v(id, name, type, handler, folder_id, attachment_id, owner_id, access_internal, active, shortcut_document_id);
SELECT oom_enterprise.keep('documents_document');
CREATE TABLE oom_enterprise.e_documents_access AS SELECT 1 AS id, 12 AS document_id, 901 AS partner_id, 'view' AS role, NULL::timestamp AS expiration_date;
SELECT oom_enterprise.keep('documents_access');
CREATE TABLE oom_enterprise.e_spreadsheet_template AS SELECT 1 AS id, '{"en_US": "Quote sheet"}'::jsonb AS name, 10 AS sequence UNION ALL SELECT 2, '{"en_US": "Shipped"}', 20;
SELECT oom_enterprise.keep('spreadsheet_template');
CREATE TABLE IF NOT EXISTS oom_enterprise.off (name text PRIMARY KEY);
INSERT INTO oom_enterprise.boards VALUES ('Leads', 'spreadsheet_dashboard_crm'),
  ('Orders', 'spreadsheet_dashboard_purchase_stock'), ('Desk', 'spreadsheet_dashboard_helpdesk'),
  ('Books', 'spreadsheet_dashboard_account_reports');
INSERT INTO oom_enterprise.off (name) VALUES ('documents_spreadsheet'), ('spreadsheet_dashboard_planning');
INSERT INTO ir_model_data (module, name, model, res_id) VALUES ('documents_spreadsheet', 'template_shipped', 'spreadsheet.template', 2);
INSERT INTO mail_message (id, model, res_id, message_type, body, date) VALUES
  (9001, 'oom:documents.document', 12, 'comment', '<p>Agreed in the meeting</p>', '2024-05-01 10:00');
SELECT setval(pg_get_serial_sequence(t, 'id'), 100000) FROM unnest(ARRAY['res_partner', 'res_users', 'spreadsheet_dashboard', 'spreadsheet_dashboard_group', 'ir_attachment', 'mail_message']) t;
