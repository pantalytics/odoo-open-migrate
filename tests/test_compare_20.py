"""Check 1 on what 19.0 to 20.0 moves: explained when the rows say so, a failure otherwise."""

import pytest

from odoo_open_migrate.compare_records import explain

ASIDE = "openupgrade_legacy_20_0_resource_calendar_attendance"


class Cmp:
    """Per database the ids of a table, and what each more specific question answers."""

    def __init__(self, ref, work, answers=None, tables=()):
        self.ids, self.answers = {"ref": ref, "work": work}, answers or {}
        self.work_tables, self.asked = set(tables), []

    enterprise = ()

    def tables(self, db):
        return self.work_tables if db == "work" else set()

    def customers(self, db, model):
        return "CUSTOMERS"

    def q(self, db, sql, limit=0):
        self.asked.append((db, sql))
        for words, ids in self.answers.items():
            if words in sql:
                return [{"id": i, "parent": i + 100} for i in ids]
        if "CUSTOMERS" in sql and "GROUP BY 1" in sql:
            return [{"b": 0, "h": str(sorted(self.ids[db]))}]
        if "CUSTOMERS" in sql:
            return [{"id": i} for i in self.ids[db]]
        return []


def test_parent_accounts_are_made_of_account_groups():
    cmp = Cmp({1}, {1, 2, 3}, {"parent_id": [2, 3]})
    assert explain(cmp, "account.account") == "2 made of account.group"


def test_a_new_account_that_is_no_parent_fails():
    assert explain(Cmp({1}, {1, 2, 3}, {"parent_id": [2]}), "account.account") is None


def test_lunch_lines_are_explained_when_kept_aside():
    cmp = Cmp({1, 2}, {1}, {ASIDE: [2]}, tables={ASIDE})
    assert "kept in " + ASIDE in explain(cmp, "resource.calendar.attendance")


@pytest.mark.parametrize("tables, kept", [(set(), [2]), ({ASIDE}, [])])
def test_other_lost_working_hours_fail(tables, kept):
    cmp = Cmp({1, 2}, {1}, {ASIDE: kept}, tables=tables)
    assert explain(cmp, "resource.calendar.attendance") is None


def test_code_history_only_of_a_modules_own_action():
    cmp = Cmp({1}, {1, 2}, {"d.model = 'ir.actions.server'": [2]})
    why = explain(cmp, "ir.actions.server.history")
    assert why == "1 made with a ir.actions.server of Odoo's own"
    assert explain(Cmp({1}, {1, 2}), "ir.actions.server.history") is None


def test_a_draft_scrap_makes_a_move_and_another_new_move_fails():
    assert explain(Cmp({1}, {1, 2}, {"is_scrap": [2]}), "stock.move")
    assert explain(Cmp({1}, {1, 2}), "stock.move") is None
