"""Which models checks 1 and 5 leave out after Enterprise went, against a real PostgreSQL.

OOM_DOCKER=1 pytest tests/integration/test_compare_enterprise_sql.py   (about ten seconds)
"""

import json
import os

import pytest

from odoo_open_migrate.compare import Compare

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
        def query(self, job_dir, db, text, limit=0, timeout_ms=0):
            if "pg_class" in text:
                return [{"t": "ir_attachment", "r": 1}]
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
