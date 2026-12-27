"""An open module comes only when the backup has something for it."""

import json
import sqlite3

import pytest

from odoo_open_migrate.community import code, plan
from odoo_open_migrate.community.plan import Plan

CLOSING = "https://github.com/OCA/account-closing"
SOME = "https://github.com/some/app"
ALL = Plan(["pan_accounting", "pan_shop_floor", *plan.WITH], [SOME, CLOSING], [*plan.LOADS])
KEPT = {
    "account_loan": ["id"],
    "account_move_line": ["id", "deferred_start_date", "deferred_end_date"],
    "account_journal": ["id", "account_online_account_id"],
    "account_transfer_model": ["id"],
    "account_analytic_line": ["id", "validated"],
    "hr_employee": ["id", "timesheet_manager_id", "last_validated_timesheet_date"],
    "timer_timer": ["id", "timer_start"],
    "appointment_type": ["id", "create_uid", "write_uid"],
    "calendar_event": ["id", "appointment_type_id"],
    "worksheet_template": ["id", "create_uid", "write_uid"],
    "project_task": ["id", "worksheet_template_id"],
    "mrp_workcenter": ["id", "employee_costs_hour"],
    "mrp_workcenter_productivity": ["id", "employee_cost"],
}
HOURS = ["pan_timesheets", "pan_timesheets_sale"]


def ask(question, rows):
    """SQLite in the place of PostgreSQL: the same SQL, but for what each calls JSON."""
    db = sqlite3.connect(":memory:")
    db.execute(f"ATTACH ':memory:' AS {plan.SCHEMA}")
    for table, names in KEPT.items():
        db.execute(f"CREATE TABLE {plan.SCHEMA}.e_{table} ({', '.join(names)})")
    db.execute("CREATE TABLE account_analytic_line (id, project_id)")
    db.execute("INSERT INTO account_analytic_line VALUES (1, 7), (2, NULL)")
    db.execute(f"CREATE TABLE {plan.SCHEMA}.designs (id, model)")
    db.execute(f"CREATE TABLE {plan.SCHEMA}.asked (model, relation)")
    db.execute(f"INSERT INTO {plan.SCHEMA}.designs VALUES (1, 'x_job'), (2, 'x_check')")
    db.execute(
        f"INSERT INTO {plan.SCHEMA}.asked VALUES ('x_job', 'project.task'), "
        "('x_check', 'quality.check')"
    )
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
        (["e_account_loan VALUES (1)"], ["pan_accounting_loan"]),
        (["e_account_move_line VALUES (1, NULL, NULL)"], []),
        (["e_account_move_line VALUES (1, 'x', 'y')"], ["pan_accounting_deferral"]),
        (["e_account_journal VALUES (1, NULL)"], []),
        (["e_account_journal VALUES (1, 4)"], ["pan_accounting_bank_sync"]),
        (["e_account_transfer_model VALUES (1)"], ["pan_accounting_transfer"]),
        # hours, not a line of an invoice; a clock that runs; who approves
        (["e_account_analytic_line VALUES (1, 0)"], HOURS),
        (["e_account_analytic_line VALUES (2, 0)"], []),
        (["e_timer_timer VALUES (1, NULL)"], []),
        (["e_timer_timer VALUES (1, 'x')"], HOURS),
        (["e_hr_employee VALUES (1, NULL, NULL)"], []),
        (["e_hr_employee VALUES (1, 5, NULL)"], HOURS),
        # the ones the installation made were never used
        (["e_appointment_type VALUES (1, 1, 1)"], []),
        (["e_appointment_type VALUES (1, 1, 2)"], ["pan_appointments"]),
        (["e_calendar_event VALUES (1, 4)"], ["pan_appointments"]),
        (["e_worksheet_template VALUES (1, 1, 1)"], []),
        (["e_worksheet_template VALUES (1, 1, 2)"], ["pan_field_service_worksheet"]),
        (["e_worksheet_template VALUES (2, 2, 2)"], []),  # of a quality check
        (["e_project_task VALUES (1, 1)"], ["pan_field_service_worksheet"]),
    ],
)
def test_a_module_comes_when_there_is_a_row_for_it(rows, found):
    assert ask(plan.question(ALL.install, columns()), rows) == found


def test_a_table_or_column_the_backup_lacks_is_not_asked_for():
    asked = plan.question(ALL.install, columns({"account_journal": ["id"]}))
    assert "account_journal" not in asked and "account_loan" not in asked
    asked = plan.question(ALL.install, columns({"mrp_workcenter": ["id"]}))
    assert "mrp_workcenter" not in asked and "mrp_workorder" not in asked
    assert plan.question(["pan_accounting", "pan_shop_floor"], columns()) == "SELECT '[]'"


def test_what_is_left_out_takes_its_load_and_its_repository_along():
    left = plan.only(ALL, ["pan_accounting_loan"])
    assert left.install == ["pan_accounting", "pan_shop_floor", "pan_accounting_loan"]
    assert CLOSING not in left.repos and SOME in left.repos
    assert "loans" in left.loads and "accounting" in left.loads and "shop_floor" in left.loads
    others = {"deferrals", "transfers", "fiscal_categories", "bank_sync", "shop_floor_cost"}
    assert not others & set(left.loads)
    assert "shop_floor_cost" in plan.only(ALL, ["pan_shop_floor_cost"]).loads
    assert plan.only(ALL, ["pan_accounting_deferral"]).repos == ALL.repos
    assert plan.only(ALL, [*plan.WITH]) == ALL


def test_every_module_that_may_be_left_out_has_a_load():
    assert set(plan.WITH) <= set(plan.LOADS.values())


@pytest.mark.parametrize(
    ("modules", "found", "comes"),
    [
        (["account_accountant"], [], ["pan_accounting_statements"]),  # it never had loans
        (["account_accountant", "account_loans"], [], ["pan_accounting_statements"]),  # no row
        (["account_accountant", "account_loans"], ["pan_accounting_loan"],
         ["pan_accounting_statements"]),  # by the plan, with its load
    ],
)  # fmt: skip
def test_what_installs_itself_only_comes_when_there_is_something_for_it(
    tmp_path, modules, found, comes
):
    url = f"{code.OURS}open-accounting"
    for name in ("pan_accounting", "pan_accounting_loan", "pan_accounting_statements"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "__init__.py").write_text("")
        needs = [] if name == "pan_accounting" else ["pan_accounting"]
        said = {
            "name": name,
            "version": "19.0.1.0.0",
            "depends": needs,
            "auto_install": bool(needs),
        }
        (folder / "__manifest__.py").write_text(repr(said))
    asked = plan.only(plan.plan(modules), found)
    beside = code.beside(asked.install, {url: ("c", tmp_path)}, set(), plan.nothing_for(asked))
    assert beside == comes
    assert ("loans" in asked.loads) == ("pan_accounting_loan" in asked.install) == bool(found)
