"""testcopy.sql on a real PostgreSQL: it runs with and without the tables it is about.

OOM_DOCKER=1 pytest -m docker tests/integration/test_testcopy_sql.py
"""

import os
from pathlib import Path

import pytest

import odoo_open_migrate.runner

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="set OOM_DOCKER=1 to run"),
]
SQL = (Path(odoo_open_migrate.runner.__file__).parent / "testcopy.sql").read_text()

TABLES = """\
CREATE TABLE payment_provider (id int, state text, is_published bool);
INSERT INTO payment_provider VALUES (1, 'test', true);
CREATE TABLE ir_mail_server (id int, google_gmail_refresh_token text);
INSERT INTO ir_mail_server VALUES (1, 'secret');
CREATE TABLE fetchmail_server (id int, password text);
INSERT INTO fetchmail_server VALUES (1, 'secret');
CREATE TABLE ir_act_server (id int, code text);
INSERT INTO ir_act_server VALUES (1, 'model.update_notification(None)'), (2, 'model.clean()');
CREATE TABLE ir_cron (id int, ir_actions_server_id int);
INSERT INTO ir_cron VALUES (11, 1), (12, 2);
CREATE TABLE ir_model_data (module text, name text, model text, res_id int);
INSERT INTO ir_model_data VALUES
  ('mail', 'ir_cron_module_update_notification', 'ir.cron', 11), ('mail', 'other', 'ir.cron', 12);
"""


def test_a_database_without_these_tables(sql):
    done = sql(SQL)
    assert done.returncode == 0, done.stderr


def test_what_neutralize_leaves_is_off_and_empty(sql):
    assert sql(TABLES).returncode == 0
    done = sql(SQL)
    assert done.returncode == 0, done.stderr
    look = """SELECT concat_ws('|', (SELECT state || is_published FROM payment_provider),
      (SELECT coalesce(google_gmail_refresh_token, 'none') FROM ir_mail_server),
      (SELECT coalesce(password, 'none') FROM fetchmail_server),
      (SELECT string_agg(code, '|' ORDER BY id) FROM ir_act_server))"""
    assert sql(look).stdout.strip() == "disabledfalse|none|none|# test copy|model.clean()"
