"""Checks 6, 9 and 14: rights that came, and what does not work any more in plain words."""

import pytest

from odoo_open_migrate import compare_custom, compare_users
from odoo_open_migrate.compare import Compare

GONE = [{"model": "res.partner", "field": "mobile"}]


def look(**kw):
    empty = {"views": [], "actions": [], "refs": [], "pages": [], "looked": {"views": 3}}
    return empty | kw


def view(what, **kw):
    named = {"id": 1, "name": "Mine", "model": "res.partner", "type": "form", "on": "base.form"}
    return named | {"what": what, "why": "field", "missing": GONE} | kw


@pytest.mark.parametrize(
    "seen, ok, words",
    [
        (look(), True, None),
        (look(views=[view("adjusted")]), True, "Left out what no longer fits"),
        (look(views=[view("switched off")]), True, "Switched off so the screen opens"),
        (look(views=[view("broken")]), False, "This screen does not open"),
        (look(pages=[{"url": "/shop", "who": "visitor"}]), False, "Gives a visitor an error"),
        (
            look(actions=[{"id": 1, "name": "Sales/Mine", "why": "model", "model": "x"}]),
            False,
            "what it shows is not in the new version",
        ),
        (look(not_looked=["pages: KeyError"]), None, None),
    ],
)
def test_check9_fails_only_when_something_does_not_open(seen, ok, words):
    result = compare_custom.screens(seen)
    assert result["ok"] is ok
    details = [i["detail"] for i in result["attention"]]
    assert words is None or any(words in d for d in details)


def test_what_uses_a_field_that_went_is_named_with_where_it_is():
    result = compare_custom.screens(look(views=[view("adjusted")]))
    (item,) = result["attention"]
    assert item["what"] == 'View "Mine (on base.form)"'
    assert "the field mobile (of res.partner), not in the new version" in item["detail"]
    assert "Mine (before the upgrade)" in item["detail"] and item["where"].endswith("Views")
    assert "Mine" not in result["detail"]


class Runner:
    def __init__(self, answers):
        self.answers = answers

    def query(self, job_dir, db, sql, limit=0, timeout_ms=0):
        for (side, words), rows in self.answers.items():
            if side in (db, "*") and words in sql:
                return rows
        return []


@pytest.mark.parametrize(
    "kind, ok", [("automation", False), ("cron", False), ("filter", True), ("template", True)]
)
def test_check14_what_runs_by_itself_fails_and_the_rest_is_named(tmp_path, kind, ok):
    ref = {"kind": kind, "id": 1, "name": "Mine", "model": "res.partner", "missing": GONE}
    result = compare_custom.set_up(Compare(Runner({}), tmp_path), look(refs=[ref]))
    assert result["ok"] is ok
    assert [i["stops"] for i in result["attention"]] == [not ok]


USER = {"id": 2, "login": "a", "active": True, "password": "x", "second_step": "", "owned": False}


def rights(before, after, was=("base.group_user", "base.group_system"), now=None):
    return {
        ("*", "FROM res_users t"): [USER],
        ("ref", "WITH RECURSIVE"): [{"uid": 2, "g": g} for g in before],
        ("work", "WITH RECURSIVE"): [{"uid": 2, "g": g} for g in after],
        ("ref", "AS g FROM res_groups g"): [{"g": g} for g in was],
        ("work", "AS g FROM res_groups g"): [{"g": g} for g in now or was],
    }


def check6(tmp_path, answers, hops=()):
    return compare_users.users(Compare(Runner(answers), tmp_path), list(hops))


def test_check6_an_added_right_fails_and_is_named(tmp_path):
    result = check6(tmp_path, rights(["base.group_user"], ["base.group_user", "base.group_system"]))
    assert result["ok"] is False
    assert "rights added for 1 users (ids 2): base.group_system" in result["detail"]


def test_check6_a_group_new_in_the_version_is_no_added_right(tmp_path):
    now = ("base.group_user", "base.group_system", "base.group_new")
    result = check6(tmp_path, rights(["base.group_user"], ["base.group_user", now[2]], now=now))
    assert result["ok"] and "1 groups are new in this version: base.group_new" in result["detail"]


@pytest.mark.parametrize(
    "change, words",
    [
        ({"password": "y"}, "another password"),
        ({"active": False}, "login or active changed"),
        ({"second_step": "y"}, "another second step"),
    ],
)
def test_check6_the_user_itself(tmp_path, change, words):
    answers = {("work", "FROM res_users t"): [USER | change]} | rights([], [])
    result = check6(tmp_path, answers)
    assert result["ok"] is False and words in result["detail"]


@pytest.mark.parametrize(
    "on, words",
    [
        ("helpdesk.ticket", "for helpdesk.ticket, which went with Enterprise"),
        ("res.partner", "You made this, and it is not in the new version."),
    ],
)
def test_check14_says_where_the_text_of_an_automation_on_enterprise_is(
    tmp_path, monkeypatch, on, words
):
    runner = Runner(
        {
            ("ref", "SELECT t.id, m.model FROM base_automation"): [{"id": 4, "model": on}],
            ("ref", "FROM base_automation t WHERE"): [{"id": 4, "name": "Mine"}],
        }
    )
    cmp = Compare(runner, tmp_path, ["helpdesk"])
    monkeypatch.setattr(cmp, "both", lambda *names: names == ("base_automation",))
    monkeypatch.setattr(cmp, "one_side", lambda db: {"helpdesk.ticket"})
    result = compare_custom.set_up(cmp, look())
    (item,) = result["attention"]
    assert words in item["detail"] and item["stops"] and not result["ok"]
    assert ("data/ir_act_server.csv" in item["detail"]) is (on == "helpdesk.ticket")
