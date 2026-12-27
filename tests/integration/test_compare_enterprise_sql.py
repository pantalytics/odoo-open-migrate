"""Which models checks 1 and 5 leave out after Enterprise went, against a real PostgreSQL.

OOM_DOCKER=1 pytest tests/integration/test_compare_enterprise_sql.py   (about ten seconds)
"""

import json
import os

import pytest

from odoo_open_migrate.compare import Compare
from odoo_open_migrate.compare_custom import _of_worksheets

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="needs OOM_DOCKER=1"),
]

BOOKS = """
CREATE TABLE ir_module_module (id int, name text, state text);
CREATE TABLE ir_module_module_dependency (name text, module_id int);
CREATE TABLE ir_model (id int, model text);
CREATE TABLE ir_model_data (module text, model text, res_id int);
CREATE TABLE ir_attachment (id int, type text, url text, res_model text, res_id int, checksum text);
INSERT INTO ir_model VALUES (1, 'res.partner'), (2, 'helpdesk.ticket'), (3, 'x.quote'),
  (4, 'x_studio'), (5, 'helpdesk.mgmt.ticket');
INSERT INTO ir_model_data VALUES ('base', 'ir.model', 1), ('x_quote', 'ir.model', 1),
  ('x_quote', 'ir.model', 3), ('__import__', 'ir.model', 3),
  ('studio_customization', 'ir.model', 4);
INSERT INTO ir_module_module VALUES (1, 'base', 'installed'), (3, 'x_quote', 'installed'),
  (4, 'studio_customization', 'installed');
INSERT INTO ir_attachment VALUES (1, 'binary', NULL, 'res.partner', 1, 'a');
"""
REF = """
DELETE FROM ir_model WHERE id = 5;
INSERT INTO ir_module_module VALUES (2, 'helpdesk', 'installed');
INSERT INTO ir_module_module_dependency VALUES ('base', 2), ('helpdesk', 3);
INSERT INTO ir_model_data VALUES ('helpdesk', 'ir.model', 2), ('x_quote', 'ir.model', 2),
  ('studio_customization', 'ir.model', 2);
INSERT INTO ir_attachment VALUES (2, 'binary', NULL, 'helpdesk.ticket', 1, 'b'),
  (3, 'binary', NULL, 'x.quote', 1, 'c');
"""
WORK = """
DELETE FROM ir_model WHERE id = 2;
INSERT INTO ir_module_module VALUES (2, 'pan_helpdesk', 'installed');
INSERT INTO ir_module_module_dependency VALUES ('base', 2), ('pan_helpdesk', 3);
INSERT INTO ir_model_data VALUES ('pan_helpdesk', 'ir.model', 5);
"""
FILE = "INSERT INTO ir_attachment VALUES (3, 'binary', NULL, 'x.quote', 1, 'c')"


@pytest.fixture
def compare(sql, tmp_path):
    def run(text):
        out = sql(text)
        assert out.returncode == 0, out.stderr
        return out.stdout

    for side, rows in (("ref", REF), ("work", WORK)):
        run(f"CREATE SCHEMA {side}; SET search_path = {side}; {BOOKS} {rows}")

    class Runner:
        there = ("ir_attachment",)

        def query(self, job_dir, db, text, limit=0, timeout_ms=0):
            if "pg_class" in text:
                return [{"t": name, "r": 1} for name in self.there]
            rows = run(f"SET search_path = {db}; SELECT json_agg(q) FROM ({text}) q")
            return json.loads(rows.strip() or "[]")

        def settled(self, job_dir):
            return {"installed": [{"name": "pan_helpdesk"}]}

    return Compare(Runner(), tmp_path, ["helpdesk"]), run


def test_an_app_kept_with_new_code_is_compared(compare):
    cmp, run = compare
    assert cmp.one_side("ref") == {"helpdesk.ticket"}
    assert cmp.one_side("work") == {"helpdesk.mgmt.ticket"}
    lost = cmp.attachments()
    assert lost["ok"] is False and "1 missing: ids 3" in lost["detail"]
    run(f"SET search_path = work; {FILE}")
    assert cmp.attachments()["ok"] is True


def test_an_app_left_out_is_not(compare):
    cmp, run = compare
    run("SET search_path = work; DELETE FROM ir_model WHERE id = 3")
    assert cmp.one_side("ref") == {"helpdesk.ticket", "x.quote"}
    assert cmp.attachments()["ok"] is True


SHEETS = """
CREATE TABLE worksheet_template (id int, model_id int, action_id int);
CREATE TABLE ir_act_window (res_model text, id int);
CREATE TABLE ir_model_fields (model text, ttype text, relation text);
ALTER TABLE ir_model ADD state text;
INSERT INTO ir_model VALUES (20, 'x_sheet', 'manual'), (21, 'x_sheet_line', 'manual'),
  (22, 'x_boiler', 'manual'), (23, 'x_van', 'manual');
INSERT INTO worksheet_template VALUES (1, 20, 5), (2, 1, 6);
INSERT INTO ir_model_fields VALUES ('x_sheet', 'one2many', 'x_sheet_line'),
  ('x_sheet', 'one2many', 'x_boiler'), ('x_sheet', 'one2many', 'x_van'),
  ('x_sheet_line', 'many2one', 'x_sheet'), ('res.partner', 'many2one', 'x_van');
INSERT INTO ir_act_window VALUES ('x_boiler', 4), ('x_sheet', 5),
  ('res.partner', 6), ('x_sheet', 7);
"""


def test_a_worksheet_goes_with_its_design_and_the_customers_own_models_are_compared(compare):
    cmp, run = compare
    run(f"SET search_path = ref; {SHEETS}")
    type(cmp.runner).there = ("ir_attachment", "worksheet_template")
    assert not {"x_sheet", "x_boiler"} & Compare(cmp.runner, cmp.job_dir, ["helpdesk"]).one_side(
        "ref"
    )
    cmp = Compare(cmp.runner, cmp.job_dir, ["helpdesk", "worksheet"])
    assert cmp.one_side("ref") == {"helpdesk.ticket", "x_sheet", "x_sheet_line"}
    # Its own window goes with it. One a person made on it, or on anything else, is named.
    assert _of_worksheets(cmp) == {5}
    run("SET search_path = work; INSERT INTO ir_model VALUES (21, 'x_sheet_line')")
    cmp = Compare(cmp.runner, cmp.job_dir, ["helpdesk", "worksheet"])
    assert cmp.one_side("ref") == {"helpdesk.ticket", "x_sheet"}
