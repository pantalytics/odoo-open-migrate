"""strip.sql against a real PostgreSQL, on the columns it reads: mail templates and their files.

OOM_DOCKER=1 pytest tests/integration/test_strip_sql.py   (about ten seconds)
"""

import os

import pytest

from odoo_open_migrate.runner.community import strip_sql

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="needs OOM_DOCKER=1"),
]

BOOKS = """
CREATE TABLE ir_module_module (id int, name text, state text, latest_version text,
  auto_install bool, license text);
CREATE TABLE ir_module_module_dependency (name text, module_id int);
CREATE TABLE ir_model (id int PRIMARY KEY, model text, transient bool, state text);
CREATE TABLE ir_model_data (id int, module text, name text, model text, res_id int,
  noupdate bool);
CREATE TABLE ir_model_fields (id int PRIMARY KEY, model text, name text, ttype text, relation text,
  relation_table text, relation_field text, column1 text, column2 text, store bool, state text,
  related text, depends text, field_description jsonb);
CREATE TABLE ir_model_fields_selection (id int, field_id int, value text, sequence int,
  name jsonb);
CREATE TABLE ir_model_constraint (name text, module int, model int);
CREATE TABLE ir_model_relation (name text, module int);
CREATE TABLE ir_ui_view (id int, name text, model text, type text, key text,
  inherit_id int, arch_db jsonb, arch_updated bool, write_uid int);
CREATE TABLE ir_act_window (id int, res_model text, view_mode text);
CREATE TABLE ir_act_window_view (view_mode text);
CREATE TABLE ir_act_server (id int, model_id int);
CREATE TABLE ir_cron (ir_actions_server_id int);
CREATE TABLE ir_filters (model_id text);
CREATE TABLE ir_config_parameter (key text);
CREATE TABLE res_groups_users_rel (gid int, uid int);
CREATE TABLE ir_attachment (id int PRIMARY KEY, res_model text, res_id int);
CREATE TABLE mail_template (id int PRIMARY KEY, model_id int REFERENCES ir_model ON DELETE CASCADE);
INSERT INTO ir_module_module VALUES (1, 'base', 'installed'), (2, 'helpdesk', 'installed');
INSERT INTO ir_model VALUES (1, 'res.partner', false, 'base'),
  (2, 'helpdesk.ticket', false, 'base');
INSERT INTO ir_model_data VALUES (1, 'base', 'model_res_partner', 'ir.model', 1),
  (2, 'helpdesk', 'model_helpdesk_ticket', 'ir.model', 2);
INSERT INTO mail_template VALUES (10, 1), (20, 2), (21, 2);
INSERT INTO ir_attachment VALUES (5, 'mail.template', 20);
"""
LINKS = """
CREATE TABLE email_template_attachment_rel (
  email_template_id int REFERENCES mail_template ON DELETE CASCADE,
  attachment_id int REFERENCES ir_attachment ON DELETE CASCADE);
INSERT INTO email_template_attachment_rel VALUES (10, 5), (20, 5), (21, 5);
"""


@pytest.fixture
def psql(sql):
    def run(text):
        out = sql(text)
        assert out.returncode == 0, out.stderr
        return out.stdout.split()

    return run


def test_files_of_mail_templates_are_set_aside_with_them(psql):
    psql(BOOKS + LINKS + strip_sql(["helpdesk"]))
    assert psql("SELECT id FROM oom_enterprise.e_mail_template ORDER BY 1") == ["20", "21"]
    links = "SELECT * FROM %s ORDER BY 1"
    kept = psql(links % "oom_enterprise.e_email_template_attachment_rel")
    assert kept == ["20|5", "21|5"]
    assert psql(links % "email_template_attachment_rel") == ["10|5"]
    said = psql("SELECT kept, kind FROM oom_enterprise.tables ORDER BY 1")
    assert "e_email_template_attachment_rel|pairs" in said


def test_a_database_without_that_table(psql):
    psql(BOOKS + strip_sql(["helpdesk"]))
    names = psql("SELECT name FROM oom_enterprise.tables ORDER BY 1")
    assert "mail_template" in names and "email_template_attachment_rel" not in names


def test_no_enterprise_module_installs_itself_later(psql):
    rows = (
        "(3, 'link', 'uninstalled', NULL, true, 'OEEL-1'), "
        "(4, 'ours', 'uninstalled', NULL, true, 'LGPL-3')"
    )
    psql(BOOKS + f"INSERT INTO ir_module_module VALUES {rows};" + strip_sql(["helpdesk"]))
    assert psql("SELECT name FROM ir_module_module WHERE auto_install") == ["ours"]


VIEWS = """
INSERT INTO ir_ui_view (id, name, model, arch_db, arch_updated, write_uid) VALUES
  (30, 'standard', 'res.partner', '{"en_US": "<form/>"}', false, 1),
  (31, 'edited', 'res.partner', '{"en_US": "<form>x</form>"}', true, 1),
  (32, 'edited, Enterprise', 'helpdesk.ticket', '{"en_US": "<form>y</form>"}', true, 2),
  (33, 'Studio', 'res.partner', '{"en_US": "<data/>"}', true, 2);
INSERT INTO ir_model_data VALUES (30, 'base', 'v30', 'ir.ui.view', 30),
  (31, 'base', 'v31', 'ir.ui.view', 31), (32, 'helpdesk', 'v32', 'ir.ui.view', 32);
"""


def test_a_view_edited_by_hand_is_saved_before_the_update_writes_over_it(psql):
    psql(BOOKS + VIEWS)
    psql("UPDATE ir_module_module SET latest_version = '19.0.1.3'")
    psql(strip_sql(["helpdesk"]))
    assert psql("SELECT id, base FROM oom_enterprise.edited") == ["31|19.0.1.3"]
    assert psql("SELECT id, why = 'on Enterprise' FROM oom_enterprise.views") == ["32|t"]


CHATTER = """
CREATE TABLE mail_message (id int PRIMARY KEY, model text, res_id int, date timestamp);
CREATE TABLE mail_tracking_value (id int, mail_message_id int REFERENCES mail_message, %s int,
  old_value_char text, new_value_char text);
INSERT INTO ir_model_fields (id, model, name, ttype, store, state, field_description) VALUES
  (100, 'helpdesk.ticket', 'stage', 'char', true, 'base', '{"en_US": "Stage"}'),
  (101, 'res.partner', 'phone', 'char', true, 'base', '{"en_US": "Phone"}');
INSERT INTO mail_message VALUES (1, 'helpdesk.ticket', 7, now()), (2, 'res.partner', 8, now());
INSERT INTO mail_tracking_value VALUES (1, 1, 100, 'New', 'Solved'), (2, 2, 101, '1', '2');
"""


@pytest.mark.parametrize("column", ["field", "field_id"])  # 16.0's name, and since 17.0
def test_a_field_change_is_set_aside_with_the_name_of_its_field(psql, column):
    psql(BOOKS + CHATTER % column + strip_sql(["helpdesk"]))
    kept = "SELECT id, record_id, field_name, field_label, old_value_char, new_value_char"
    assert psql(f"{kept} FROM oom_enterprise.e_mail_tracking_value") == [
        "1|7|stage|Stage|New|Solved"
    ]


def test_the_table_and_columns_of_a_link_are_known(psql):
    psql(
        BOOKS + "INSERT INTO ir_model_fields (id, model, name, ttype, relation, relation_table, "
        "column1, column2, store, state) VALUES (102, 'helpdesk.ticket', 'who', 'many2many', "
        "'res.partner', 'some_rel', 'ticket', 'partner', true, 'base');"
    )
    psql(strip_sql(["helpdesk"]))
    sql = "SELECT link, link_from, link_to FROM oom_enterprise.fields WHERE name = 'who'"
    assert psql(sql) == ["some_rel|ticket|partner"]


GROUPS = """
CREATE TABLE res_groups_implied_rel (gid int, hid int);
INSERT INTO ir_model_data VALUES (50, 'base', 'group_user', 'res.groups', 50),
  (51, 'stock', 'group_stock_user', 'res.groups', 51),
  (52, 'helpdesk', 'group_user', 'res.groups', 52),
  (53, 'helpdesk', 'group_manager', 'res.groups', 53);
INSERT INTO res_groups_implied_rel VALUES (53, 52), (52, 51), (51, 50);
INSERT INTO res_groups_users_rel (uid, gid) VALUES (7, 53), (8, 53), (8, 51), (9, 50);
"""


def test_a_right_that_came_with_one_of_enterprises_stays(psql):
    """The manager of the app (7) had Inventory by that alone; 8 was given it, 9 never had it."""
    psql(BOOKS + GROUPS + strip_sql(["helpdesk"]))
    theirs = "SELECT uid, gid FROM res_groups_users_rel WHERE gid NOT IN (52, 53) ORDER BY 1, 2"
    assert psql(theirs) == ["7|50", "7|51", "8|51", "9|50"]


BANK = """
INSERT INTO ir_module_module VALUES (3, 'account_online_synchronization', 'installed');
INSERT INTO ir_model VALUES (3, 'account.online.link', false, 'base'),
  (4, 'account.online.account', false, 'base'), (5, 'account.journal', false, 'base');
INSERT INTO ir_model_data VALUES
  (3, 'account_online_synchronization', 'model_account_online_link', 'ir.model', 3),
  (4, 'account_online_synchronization', 'model_account_online_account', 'ir.model', 4),
  (5, 'base', 'model_account_journal', 'ir.model', 5);
CREATE TABLE account_online_link (id int PRIMARY KEY, name text, state text, client_id varchar,
  refresh_token varchar, access_token varchar, provider_data text, a_new_secret text, last int);
CREATE TABLE account_online_account (id int PRIMARY KEY, account_online_link_id int, name text,
  account_number text, online_identifier varchar, account_data text);
CREATE TABLE account_journal (id int PRIMARY KEY, name text);
CREATE TABLE mail_message (id int PRIMARY KEY, model text, res_id int, date timestamp, body text,
  subject text);
CREATE TABLE mail_tracking_value (id int, mail_message_id int REFERENCES mail_message, field_id int,
  old_value_char text, new_value_char text);
INSERT INTO account_online_link VALUES (1, 'Demo Bank', 'connected', 'SECRET-client-1',
  'SECRET-refresh-1', 'SECRET-access-1', '{"k": "SECRET-data"}', 'SECRET-new-1', 5);
INSERT INTO account_online_account VALUES (1, 1, 'Current', 'NL91ABNA0417164300', 'SECRET-ident',
  'SECRET-account');
INSERT INTO account_journal VALUES (7, 'Bank');
INSERT INTO ir_model_fields (id, model, name, ttype, store, state, field_description) VALUES
  (300, 'account.online.link', 'client_id', 'char', true, 'base', '{"en_US": "Client"}'),
  (301, 'account.online.link', 'state', 'char', true, 'base', '{"en_US": "State"}');
INSERT INTO mail_message VALUES
  (1, 'account.online.link', 1, now(), 'Client SECRET-client-1 failed', 'SECRET-access-1'),
  (2, 'account.journal', 7, now(), 'No answer for SECRET-client-1 today', NULL),
  (3, 'res.partner', 8, now(), 'Nothing to do with it', NULL);
INSERT INTO mail_tracking_value VALUES (1, 1, 300, 'SECRET-client-0', 'SECRET-client-1'),
  (2, 1, 301, 'draft', 'connected');
"""
EVERY_TABLE = """
CREATE TEMP TABLE seen (t text);
DO $$ DECLARE r record; n int; BEGIN
  FOR r IN SELECT table_schema s, table_name t FROM information_schema.tables
            WHERE table_schema IN ('public', 'oom_enterprise') AND table_type = 'BASE TABLE' LOOP
    EXECUTE format('SELECT count(*) FROM %I.%I x WHERE position($1 IN x::text) > 0', r.s, r.t)
      INTO n USING 'SECRET';
    IF n > 0 THEN INSERT INTO seen VALUES (r.s || '.' || r.t); END IF;
  END LOOP;
END $$;
SELECT 'found:' || t FROM seen;
"""


def test_no_key_to_a_bank_is_left_anywhere(psql):
    """Looked for in every column of every table, the chatter's too."""
    before = [x for x in psql(BOOKS + BANK + EVERY_TABLE) if x.startswith("found:")]
    assert len(before) == 4, before
    psql(strip_sql(["helpdesk", "account_online_synchronization"]))
    assert not [x for x in psql(EVERY_TABLE) if x.startswith("found:")]
    kept = "SELECT id, state FROM oom_enterprise.e_account_online_link"
    assert psql(kept) == ["1|connected"]
    assert psql("SELECT account_number FROM oom_enterprise.e_account_online_account") == [
        "NL91ABNA0417164300"
    ]
    quoted = "SELECT body = 'No answer for *** today' FROM mail_message WHERE id = 2"
    assert psql(quoted) == ["t"]
    assert psql("SELECT id FROM oom_enterprise.e_mail_tracking_value") == ["2"]


OWN = """
ALTER TABLE ir_act_server ADD name text, ADD code text;
CREATE TABLE base_automation (id int, name text, model_id int);
INSERT INTO ir_act_server VALUES (30, 2, 'Mine', 'record.x_kind=1'), (31, 2, 'The app', 'pass'),
  (32, 1, 'On a contact', 'pass');
INSERT INTO base_automation VALUES (40, 'NewTicket', 2), (41, 'On a new contact', 1);
INSERT INTO ir_model_data VALUES (60, 'helpdesk', 'an_action', 'ir.actions.server', 31),
  (61, 'studio_customization', 'mine', 'ir.actions.server', 30);
INSERT INTO ir_model_fields (id, model, name, ttype, store, state, field_description) VALUES
  (102, 'helpdesk.ticket', 'x_kind', 'selection', true, 'manual', '{"en_US": "Kind"}'),
  (103, 'helpdesk.ticket', 'kind', 'selection', true, 'base', '{"en_US": "Kind"}');
INSERT INTO ir_model_fields_selection VALUES (1, 102, 'b', 2, '{"en_US": "Power"}'),
  (2, 102, 'a', 1, '{"en_US": "Gas"}');
"""


def test_what_a_person_made_on_enterprises_model_is_set_aside_with_its_text(psql):
    psql(BOOKS + OWN + strip_sql(["helpdesk"]))
    assert psql(
        "SELECT id, md5(code) = md5('record.x_kind=1') FROM oom_enterprise.e_ir_act_server"
    ) == ["30|t"]
    assert psql("SELECT id, name FROM oom_enterprise.e_base_automation") == ["40|NewTicket"]


def test_a_field_a_person_made_is_kept_whole_with_its_choices_in_order(psql):
    psql(BOOKS + OWN + strip_sql(["helpdesk"]))
    own = "SELECT name, own ->> 'ttype', own #>> '{selection,0,0}', own #>> '{selection,1,1,en_US}'"
    sql = f"{own} FROM oom_enterprise.fields WHERE own IS NOT NULL"
    assert psql(sql) == ["x_kind|selection|a|Power"]


WORKSHEETS = """
ALTER TABLE ir_ui_view ADD active bool DEFAULT true, ADD priority int DEFAULT 16;
ALTER TABLE ir_model_fields ADD help jsonb, ADD required bool;
INSERT INTO ir_module_module VALUES (3, 'worksheet', 'installed');
INSERT INTO ir_model VALUES (3, 'worksheet.template', false, 'base'),
  (4, 'x_sheet_1', false, 'manual'), (5, 'x_sheet_1_line', false, 'manual'),
  (6, 'x_boiler', false, 'manual'), (7, 'x_own', false, 'manual');
INSERT INTO ir_model_data VALUES (3, 'worksheet', 'model_worksheet_template', 'ir.model', 3),
  (4, 'studio_customization', 'sheet', 'ir.model', 4);
CREATE TABLE worksheet_template (id int, name text, model_id int, report_view_id int);
CREATE TABLE x_sheet_1 (id int, x_task int, x_ok bool, x_kind text);
CREATE TABLE x_sheet_1_line (id int, x_sheet int, x_name text);
CREATE TABLE x_boiler (id int, x_name text, x_sheet int);
CREATE TABLE x_own (id int, x_name text);
INSERT INTO worksheet_template VALUES (1, 'Boiler', 4, 41);
INSERT INTO x_sheet_1 VALUES (1, 7, true, 'b');
INSERT INTO x_boiler VALUES (1, 'mine', 1);
INSERT INTO ir_model_fields (id, model, name, ttype, relation, relation_field, store, state,
  field_description, required) VALUES
  (200, 'x_sheet_1', 'x_ok', 'boolean', NULL, NULL, true, 'manual', '{"en_US": "Fine?"}', true),
  (201, 'x_sheet_1', 'x_kind', 'selection', NULL, NULL, true, 'manual', '{"en_US": "Kind"}', false),
  (202, 'x_sheet_1', 'x_lines', 'one2many', 'x_sheet_1_line', 'x_sheet', true, 'manual', '{}',
    false),
  (203, 'x_sheet_1_line', 'x_sheet', 'many2one', 'x_sheet_1', NULL, true, 'manual', '{}', false),
  (204, 'x_sheet_1', 'x_boilers', 'one2many', 'x_boiler', 'x_sheet', true, 'manual', '{}', false),
  (205, 'x_boiler', 'x_sheet', 'many2one', 'x_sheet_1', NULL, true, 'manual', '{}', false);
INSERT INTO ir_model_fields_selection VALUES (1, 201, 'b', 1, '{"en_US": "Second"}'),
  (2, 201, 'a', 0, '{"en_US": "First"}');
INSERT INTO ir_act_window VALUES (1, 'x_boiler', 'form'), (2, 'x_sheet_1', 'form');
INSERT INTO ir_ui_view (id, name, model, type, arch_db) VALUES
  (40, 'form', 'x_sheet_1', 'form', '{"en_US": "<form/>"}');
INSERT INTO ir_ui_view (id, name, type, arch_db) VALUES (41, 'report', 'qweb', '{"en_US": "<t/>"}');
INSERT INTO ir_attachment VALUES (6, 'x_sheet_1', 1);
"""


def test_a_worksheet_goes_with_its_design_and_the_customers_own_models_stay(psql):
    psql(BOOKS + WORKSHEETS + strip_sql(["worksheet"]))
    left = "SELECT model FROM ir_model WHERE model LIKE 'x%' ORDER BY 1"
    assert psql(left) == ["x_boiler", "x_own"]  # opened on their own: not a part of a worksheet
    kept = "SELECT name, kind FROM oom_enterprise.tables WHERE name LIKE 'x%' ORDER BY 1"
    assert psql(kept) == ["x_boiler|columns", "x_sheet_1|table", "x_sheet_1_line|table"]
    assert psql("SELECT x_name FROM x_boiler") == ["mine"]
    assert psql("SELECT res_model FROM ir_attachment WHERE id = 6") == ["oom:x_sheet_1"]
    asked = "SELECT name, required, options::text FROM oom_enterprise.asked WHERE id IN (200, 201)"
    ok, kind = " ".join(psql(asked + " ORDER BY id")).split("x_kind")
    assert ok.strip() == "x_ok|t|" and kind.index("First") < kind.index("Second")
    assert psql("SELECT id FROM oom_enterprise.shown") == ["40"]
    assert psql("SELECT id FROM ir_ui_view") == []


def test_without_worksheets_nothing_is_asked(psql):
    psql(BOOKS + WORKSHEETS + strip_sql(["helpdesk"]))
    assert psql("SELECT count(*) FROM oom_enterprise.asked") == ["0"]
    assert psql("SELECT count(*) FROM ir_model WHERE model LIKE 'x%'") == ["4"]
