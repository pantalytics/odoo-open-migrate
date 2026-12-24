"""Check 13 on a real PostgreSQL, on two small databases written by hand.

OOM_DOCKER=1 pytest tests/integration/test_every_value_sql.py   (about a minute)
"""

import json
import os
import subprocess
from types import SimpleNamespace

import pytest

from odoo_open_migrate import compare_links
from odoo_open_migrate.compare import Compare
from odoo_open_migrate.compare_values import Values
from odoo_open_migrate.runner import readonly

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="needs OOM_DOCKER=1"),
]

BOOKS = """
CREATE TABLE ir_module_module (id serial PRIMARY KEY, name text, state text);
INSERT INTO ir_module_module (name, state) VALUES ('base', 'installed');
CREATE TABLE ir_model (id serial PRIMARY KEY, model text, transient bool);
CREATE TABLE ir_model_fields (id serial PRIMARY KEY, model_id int, model text, name text,
  ttype text, store bool, state text, relation text, relation_table text, column1 text,
  column2 text, field_description jsonb);
CREATE TABLE ir_model_data (id serial PRIMARY KEY, module text, name text, model text,
  res_id int, noupdate bool);
CREATE TABLE res_company (id serial PRIMARY KEY, name text);
INSERT INTO res_company (name) VALUES ('One'), ('Two');
CREATE TABLE res_partner (id serial PRIMARY KEY, name text, email text, active bool,
  parent_id int, write_uid int, x_note text, credit numeric, {partner});
INSERT INTO res_partner (name, email, active, parent_id, write_uid, x_note, credit)
  SELECT 'Contact ' || i, i || '@example.com', true, nullif(i % 7, 0), 1, 'note ' || i, i * 1.5
  FROM generate_series(1, 300) i;
CREATE TABLE res_partner_category (id serial PRIMARY KEY, name jsonb, write_uid int);
INSERT INTO res_partner_category (name, write_uid)
  SELECT jsonb_build_object('en_US', 'Tag ' || i, 'nl_NL', 'Label ' || i), 2
  FROM generate_series(1, 9) i;
CREATE TABLE res_partner_res_partner_category_rel (partner_id int, category_id int);
INSERT INTO res_partner_res_partner_category_rel SELECT i, i % 9 + 1 FROM generate_series(1, 300) i;
CREATE TABLE x_machine (id serial PRIMARY KEY, x_name text, x_hours float8, write_uid int);
INSERT INTO x_machine (x_name, x_hours) SELECT 'M' || i, i / 3.0 FROM generate_series(1, 5) i;
CREATE TABLE res_groups (id serial PRIMARY KEY, name text, write_uid int);
INSERT INTO res_groups (name, write_uid) VALUES ('Settings', 1), ('User', 1);
CREATE TABLE x_machine_res_groups_rel (machine_id int, group_id int);
INSERT INTO x_machine_res_groups_rel VALUES (1, 1), (5, 1);
INSERT INTO ir_model_data (module, name, model, res_id, noupdate) VALUES
  ('base', 'group_system', 'res.groups', 1, false), ('base', 'group_user', 'res.groups', 2, true),
  ('base', 'machine', 'x_machine', 5, false),
  ('base', 'partner_demo', 'res.partner', 1, false),
  ('base', 'partner_used', 'res.partner', 2, false);
UPDATE res_partner SET write_uid = 2 WHERE id = 2;
"""
FIELDS = (
    "res.partner:name char,email char,active boolean,parent_id many2one,x_note char,credit float,"
    "property_payment_term_id many2one,category_id many2many;res.partner.category:name char;"
    "x_machine:x_name char,x_hours float,group_ids many2many;res.groups:name char;"
    "res.company:name char"
)
LINKS = {
    "category_id": "'res.partner.category', 'res_partner_res_partner_category_rel', 'partner_id', "
    "'category_id'",
    "group_ids": "'res.groups', 'x_machine_res_groups_rel', 'machine_id', 'group_id'",
}
PROPERTY = """
CREATE TABLE ir_property (id serial PRIMARY KEY, fields_id int, company_id int, res_id text,
  type text, value_reference text, value_float float8, value_integer int, value_text text,
  value_datetime timestamp);
INSERT INTO ir_property (fields_id, company_id, res_id, type, value_reference)
  SELECT f.id, 1, 'res.partner,' || i, 'many2one', 'account.payment.term,' || (i % 3 + 1)
  FROM generate_series(1, 20) i, ir_model_fields f WHERE f.name = 'property_payment_term_id';
"""
COLUMN = """
CREATE TABLE ir_default (id serial PRIMARY KEY, field_id int, company_id int, user_id int,
  condition text, json_value text);
UPDATE res_partner SET property_payment_term_id = jsonb_build_object('1', id % 3 + 1)
  WHERE id <= 20;
"""


def books() -> str:
    """The rows Odoo keeps about its own models and fields."""
    out = []
    for part in FIELDS.split(";"):
        model, _, fields = part.partition(":")
        out.append(f"INSERT INTO ir_model (model, transient) VALUES ('{model}', false);")
        for field in fields.split(","):
            name, ttype = field.split()
            link = LINKS.get(name, "NULL, NULL, NULL, NULL")
            state = "manual" if name.startswith("x_") else "base"
            out.append(
                "INSERT INTO ir_model_fields (model_id, model, name, ttype, store, state, "
                "relation, relation_table, column1, column2, field_description) "
                f"SELECT id, '{model}', "
                f"'{name}', '{ttype}', {name != 'property_payment_term_id'}, '{state}', {link}, "
                f"'{{\"en_US\": \"Label\"}}' FROM ir_model WHERE model = '{model}';"
            )
    return "\n".join(out)


class Runner:
    def __init__(self, server):
        self.server = server

    def run(self, db, text):
        psql = ["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", db]
        proc = subprocess.run(
            ["docker", "exec", self.server, *psql, "-c", text], capture_output=True, text=True
        )
        assert proc.returncode == 0, proc.stderr
        return proc.stdout

    def query(self, job_dir, db, sql, limit=50, timeout_ms=0):
        rows = f"SELECT * FROM ({readonly.check(sql)}\n) q LIMIT {limit}"
        return json.loads(self.run(db, f"SELECT coalesce(json_agg(r), '[]') FROM ({rows}) r"))


@pytest.fixture(scope="module")
def runner(server):
    runner = Runner(server)
    for db, column, rest in (("ref", "x_gone text", PROPERTY), ("clean", "x_gone text", COLUMN)):
        runner.run("postgres", f"CREATE DATABASE {db}")
        extra = column + (", property_payment_term_id jsonb" if db == "clean" else "")
        runner.run(db, BOOKS.replace("{partner}", extra) + books() + rest)
    return runner


def look(runner, tmp_path, damage=""):
    runner.run("postgres", "DROP DATABASE IF EXISTS work")
    runner.run("postgres", "CREATE DATABASE work TEMPLATE clean")
    if damage:
        runner.run("work", damage)
    cmp = Compare(runner, tmp_path, hops=["17.0 to 18.0"])
    return compare_links.every_value(cmp, Values(cmp, ["17.0 to 18.0"]))


def test_the_same_data_is_no_difference(runner, tmp_path):
    result = look(runner, tmp_path)
    assert result["ok"], result["detail"]
    assert "2 kinds of links and 1 values per company compared" in result["detail"]


DAMAGES = {
    "a name": (
        "UPDATE res_partner SET name = 'x' WHERE id = 250",
        "res.partner name on 1 (ids 250)",
    ),
    "all names": ("UPDATE res_partner SET name = 'x'", "res.partner name on 298"),
    "two swapped": (
        "UPDATE res_partner p SET name = q.name FROM res_partner q "
        "WHERE (p.id, q.id) IN ((10, 11), (11, 10))",
        "res.partner name on 2 (ids 10, 11)",
    ),
    "one a person changed": ("UPDATE res_partner SET email = '' WHERE id = 2", None),
    "archived": ("UPDATE res_partner SET active = false WHERE id > 100", "active on 200"),
    "a cent": ("UPDATE res_partner SET credit = credit + 0.01 WHERE id = 9", "credit on 1 (ids 9)"),
    "an own field": ("UPDATE res_partner SET x_note = NULL WHERE id = 5", "x_note on 1 (ids 5)"),
    "an own field gone": (
        "DELETE FROM ir_model_fields WHERE name = 'x_note'; "
        "ALTER TABLE res_partner DROP COLUMN x_note",
        "your own field x_note of res.partner is gone",
    ),
    "an own table": ("UPDATE x_machine SET x_hours = 0 WHERE id = 3", "x_hours on 1 (ids 3)"),
    "a translation": (
        "UPDATE res_partner_category SET name = name - 'nl_NL' WHERE id = 4",
        "res.partner.category name on 1 (ids 4)",
    ),
    "a link gone": (
        "DELETE FROM res_partner_res_partner_category_rel WHERE partner_id = 40",
        "category_id: 1 gone (ids 40)",
    ),
    "a link more": (
        "INSERT INTO res_partner_res_partner_category_rel VALUES (41, 1)",
        "category_id: 1 new (ids 41)",
    ),
    "an own record open to everybody": (
        "DELETE FROM x_machine_res_groups_rel WHERE machine_id = 1",
        "x_machine group_ids: 1 gone (ids 1)",
    ),
    "an own record for another group": (
        "UPDATE x_machine_res_groups_rel SET group_id = 2 WHERE machine_id = 1",
        "x_machine group_ids: 1 gone, 1 new (ids 1)",
    ),
    "another value of a company": (
        "UPDATE res_partner SET property_payment_term_id = '{\"1\": 9}' WHERE id = 6",
        "property_payment_term_id on 1 (ids 6)",
    ),
    "a value of a company emptied": (
        "UPDATE res_partner SET property_payment_term_id = '{\"1\": null}' WHERE id = 6",
        "property_payment_term_id on 1 (ids 6)",
    ),
    "the next id": (
        "SELECT setval('res_partner_id_seq', 5)",
        "new records would get an id that is in use: res_partner",
    ),
}


@pytest.mark.parametrize("name", DAMAGES)
def test_a_damage_is_named_with_its_field_and_ids(runner, tmp_path, name):
    sql, words = DAMAGES[name]
    result = look(runner, tmp_path, sql)
    assert result["ok"] is False or words is None, result["detail"]
    assert (words or "email on 1 (ids 2)") in result["detail"]


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE res_partner SET name = 'New text' WHERE id = 1",  # shipped, nobody changed it
        "INSERT INTO res_partner (name) VALUES ('Made by the hop')",
        "DELETE FROM x_machine_res_groups_rel WHERE machine_id = 5",  # a module's own record
        "DELETE FROM x_machine_res_groups_rel; DELETE FROM res_groups WHERE id = 1",
        "ALTER TABLE res_partner ALTER credit TYPE float8",
        'UPDATE res_partner_category SET name = name || \'{"fr_FR": "Une"}\'',
        "ALTER TABLE x_machine ALTER x_name TYPE jsonb USING jsonb_build_object('en_US', x_name)",
    ],
)
def test_what_a_hop_may_do_is_no_difference(runner, tmp_path, sql):
    result = look(runner, tmp_path, sql)
    assert result["ok"], result["detail"]


def test_what_came_with_the_chart_of_accounts(runner):
    """16.0 names a tax group without a company (`l10n_nl.tax_group_21`), 17.0 with one."""
    runner.run("postgres", "CREATE DATABASE chart")
    rows = [
        ("l10n_nl", "tax_group_21", 1),
        ("account", "3_tax_group_9", 2),
        ("account", "tax_group_taxes", 3),
        ("__export__", "account_tax_group_4", 4),  # a person's own, exported once
    ]
    data = ", ".join(f"('{m}', '{n}', 'account.tax.group', {i})" for m, n, i in rows)
    runner.run(
        "chart",
        "CREATE TABLE ir_model_data (module text, name text, model text, res_id int);"
        f"INSERT INTO ir_model_data VALUES {data}",
    )
    values = Values.__new__(Values)
    values.cmp = SimpleNamespace(q=lambda db, sql: runner.query(None, "chart", sql))
    assert values._chart("account.tax.group") == {1, 2}
