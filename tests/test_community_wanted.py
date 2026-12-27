"""An open module comes only when the backup has something for it."""

import json
import sqlite3

import pytest

from odoo_open_migrate.community import plan
from odoo_open_migrate.community.plan import Plan

ALL = Plan(["pan_shop_floor", *plan.WITH], ["https://github.com/some/app"], [*plan.LOADS])
KEPT = {
    "mrp_workcenter": ["id", "employee_costs_hour"],
    "mrp_workcenter_productivity": ["id", "employee_cost"],
}


def ask(question, rows):
    """SQLite in the place of PostgreSQL: the same SQL, but for what each calls JSON."""
    db = sqlite3.connect(":memory:")
    db.execute(f"ATTACH ':memory:' AS {plan.SCHEMA}")
    for table, names in KEPT.items():
        db.execute(f"CREATE TABLE {plan.SCHEMA}.e_{table} ({', '.join(names)})")
    for sql in rows:
        db.execute(f"INSERT INTO {plan.SCHEMA}.{sql}")
    question = question.replace("json_agg(m)", "json_group_array(column1)")
    question = question.replace(" x(m, wanted)", "").replace("WHERE wanted", "WHERE column2")
    return json.loads(db.execute(question).fetchone()[0])


def columns(tables=KEPT):
    return {t: [[f"e_{t}", c] for c in tables[t]] for t in tables}


@pytest.mark.parametrize(
    ("rows", "found"),
    [
        ([], []),
        (["e_mrp_workcenter VALUES (1, 0)"], []),
        (["e_mrp_workcenter VALUES (1, 42.5)"], ["pan_shop_floor_cost"]),
        (["e_mrp_workcenter_productivity VALUES (1, NULL)"], []),
        (["e_mrp_workcenter_productivity VALUES (1, 30)"], ["pan_shop_floor_cost"]),
    ],
)
def test_a_module_comes_when_there_is_a_row_for_it(rows, found):
    assert ask(plan.question(ALL.install, columns()), rows) == found


def test_a_table_or_column_the_backup_lacks_is_not_asked_for():
    asked = plan.question(ALL.install, columns({"mrp_workcenter": ["id"]}))
    assert "mrp_workcenter" not in asked and "mrp_workorder" not in asked
    assert plan.question(["pan_shop_floor"], columns()) == "SELECT '[]'"


def test_what_is_left_out_takes_its_load_along():
    left = plan.only(ALL, [])
    assert left.install == ["pan_shop_floor"]
    assert "shop_floor" in left.loads and "shop_floor_cost" not in left.loads
    assert plan.only(ALL, ["pan_shop_floor_cost"]) == ALL


def test_every_module_that_may_be_left_out_has_a_load():
    assert set(plan.WITH) <= set(plan.LOADS.values())
