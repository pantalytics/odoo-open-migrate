"""An open module of Open Accounting comes only when the backup has something for it."""

import json
import sqlite3

import pytest

from odoo_open_migrate.community import plan, wanted
from odoo_open_migrate.community.plan import Plan

CLOSING = "https://github.com/OCA/account-closing"
ALL = Plan(
    ["pan_accounting", *wanted.WITH], ["https://github.com/some/app", CLOSING], [*plan.LOADS]
)
KEPT = {
    "account_loan": ["id"],
    "account_move_line": ["id", "deferred_start_date", "deferred_end_date"],
    "account_journal": ["id", "account_online_account_id"],
    "account_transfer_model": ["id"],
}


def ask(question, rows):
    """SQLite in the place of PostgreSQL: the same SQL, but for what each calls JSON."""
    db = sqlite3.connect(":memory:")
    db.execute(f"ATTACH ':memory:' AS {wanted.SCHEMA}")
    for table, names in KEPT.items():
        db.execute(f"CREATE TABLE {wanted.SCHEMA}.e_{table} ({', '.join(names)})")
    for sql in rows:
        db.execute(f"INSERT INTO {wanted.SCHEMA}.{sql}")
    question = question.replace("json_agg(m)", "json_group_array(column1)")
    question = question.replace(" x(m, wanted)", "").replace("WHERE wanted", "WHERE column2")
    return json.loads(db.execute(question).fetchone()[0])


def columns(tables=KEPT):
    return {t: [[f"e_{t}", c] for c in tables[t]] for t in tables}


@pytest.mark.parametrize(
    ("rows", "found"),
    [
        ([], []),
        (["e_account_loan VALUES (1)"], ["pan_accounting_loan"]),
        (["e_account_move_line VALUES (1, NULL, NULL)"], []),
        (["e_account_move_line VALUES (1, 'x', 'y')"], ["pan_accounting_deferral"]),
        (["e_account_journal VALUES (1, NULL)"], []),
        (["e_account_journal VALUES (1, 4)"], ["pan_accounting_bank_sync"]),
        (["e_account_transfer_model VALUES (1)"], ["pan_accounting_transfer"]),
    ],
)
def test_a_module_comes_when_there_is_a_row_for_it(rows, found):
    assert ask(wanted.question(ALL.install, columns()), rows) == found


def test_a_table_or_column_the_backup_lacks_is_not_asked_for():
    asked = wanted.question(ALL.install, columns({"account_journal": ["id"]}))
    assert "account_journal" not in asked and "account_loan" not in asked
    assert wanted.question(["pan_accounting"], columns()) == "SELECT '[]'"


def test_what_is_left_out_takes_its_load_and_its_repository_along():
    left = wanted.only(ALL, ["pan_accounting_loan"])
    assert left.install == ["pan_accounting", "pan_accounting_loan"]
    assert CLOSING not in left.repos and "https://github.com/some/app" in left.repos
    assert "loans" in left.loads and "accounting" in left.loads
    assert not {"deferrals", "transfers", "fiscal_categories", "bank_sync"} & set(left.loads)
    assert wanted.only(ALL, ["pan_accounting_deferral"]).repos == ALL.repos


def test_every_module_that_may_be_left_out_has_a_load():
    assert set(wanted.WITH) <= set(plan.LOADS.values())
