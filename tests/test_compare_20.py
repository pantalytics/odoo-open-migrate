"""Check 1 on what 19.0 to 20.0 moves: explained when the rows say so, a failure otherwise."""

import pytest

from odoo_open_migrate import compare_records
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


def test_the_first_cost_price_of_a_product_a_module_brings():
    made = {"d.model = 'product.product'": [2]}
    assert explain(Cmp({1}, {1, 2}, made), "product.value")
    assert explain(Cmp({1}, {1, 2}), "product.value") is None


class Messages(Cmp):
    """Message 2 is on server action 7, which `left` says is there on the target or not."""

    left = ()

    def q(self, db, sql, limit=0):
        if 'AS model, t."res_id"' in sql:
            return [{"id": 2, "model": "ir.actions.server", "res": 7}]
        if 'FROM "ir_act_server"' in sql:
            return [{"id": i} for i in self.left]
        return super().q(db, sql, limit)


def test_a_message_goes_with_the_record_it_was_on_and_not_without():
    cmp = Messages({1, 2}, {1, 3}, tables={"ir_act_server"})
    assert explain(cmp, "mail.message") == (
        "1 went with the record they were on, 1 made by the hop"
    )
    cmp.left = (7,)
    assert explain(cmp, "mail.message") is None


def test_addresses_made_by_the_hop_and_with_an_open_app_are_told_together(monkeypatch):
    with_app = {3}
    monkeypatch.setattr(compare_records, "came_along", lambda c, m, made: made & with_app)
    cmp = Cmp({1}, {1, 2, 3}, {"maintenance.team": [2]})
    assert explain(cmp, "mail.alias") == ("1 made by the hop, 1 made for a record in an open app")
    with_app.clear()
    assert explain(cmp, "mail.alias") is None
