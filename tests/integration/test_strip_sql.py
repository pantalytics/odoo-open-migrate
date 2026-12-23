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
  auto_install bool);
CREATE TABLE ir_module_module_dependency (name text, module_id int);
CREATE TABLE ir_model (id int PRIMARY KEY, model text, transient bool, state text);
CREATE TABLE ir_model_data (id int, module text, name text, model text, res_id int);
CREATE TABLE ir_model_fields (id int PRIMARY KEY, model text, name text, ttype text, relation text,
  relation_table text, relation_field text, store bool, state text, related text, depends text,
  field_description jsonb);
CREATE TABLE ir_model_fields_selection (id int, field_id int, value text, sequence int);
CREATE TABLE ir_model_constraint (name text, module int, model int);
CREATE TABLE ir_model_relation (name text, module int);
CREATE TABLE ir_ui_view (id int, name text, model text, type text, key text,
  inherit_id int, arch_db jsonb);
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
