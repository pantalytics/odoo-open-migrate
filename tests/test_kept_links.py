"""What the scripts put right after the open apps came in, without Docker: the ticket a job was
planned from, timers that nobody started, and what a portal user may see.

A function of a load script is taken out of its text by name; `kept` is the real one on a small
stand-in of `env`. The same three are looked at in a real Odoo by check_all.py.
"""

import ast
import sqlite3
from types import SimpleNamespace

from test_kept import HERE, Moved, kept


def function(script: str, name: str, **names):
    tree = ast.parse((HERE / "loads" / f"{script}.py").read_text())
    tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
    exec(compile(tree, script, "exec"), names)
    return names[name]


def test_a_job_points_to_the_ticket_it_was_planned_from_under_its_new_number():
    cr = Moved(
        [("helpdesk_ticket", "e_helpdesk_ticket", "table")],
        {("helpdesk.ticket", 4): ("helpdesk.ticket", 11)},
    )
    planned_from = function("field_service", "planned_from", kept=kept(cr))
    extra = {
        1: {"helpdesk_ticket_id": 4, "planned_hours": 2},
        2: {"helpdesk_ticket_id": 5},  # this ticket did not come along
        3: {"helpdesk_ticket_id": None},
    }
    assert planned_from([{"id": i} for i in (1, 2, 3, 9)], extra) == {1: 11}
    assert extra[1] == {"planned_hours": 2}  # has its place: the report is silent about it
    assert extra[2] == {"helpdesk_ticket_id": 5}  # and still names what has none


class Sqlite:
    def __init__(self):
        self.db = sqlite3.connect(":memory:").cursor()

    def execute(self, sql, params=()):
        if "oom_enterprise" not in sql:
            self.db.execute(sql, params)

    def fetchall(self):
        return self.db.fetchall()


def lines(cr):
    cr.execute("CREATE TABLE account_analytic_line (id int, unit_amount real, date_time text)")
    for row in [(1, 1.5, "09:00"), (2, 0, "10:00"), (3, None, "11:00")]:
        cr.execute("INSERT INTO account_analytic_line VALUES (?, ?, ?)", row)


def starts(cr):
    cr.execute("SELECT id, date_time FROM account_analytic_line ORDER BY id")
    return dict(cr.fetchall())


def test_a_line_without_hours_is_not_left_as_a_timer_that_runs():
    cr = Sqlite()
    lines(cr)
    kept(cr, account__analytic__line=SimpleNamespace(_fields={"date_time": 1})).stop_timers()
    assert starts(cr) == {1: "09:00", 2: None, 3: None}


def test_without_the_app_that_has_timers_no_line_is_written():
    cr = Sqlite()
    lines(cr)
    kept(cr, account__analytic__line=SimpleNamespace(_fields={})).stop_timers()
    kept(cr).stop_timers()
    assert starts(cr) == {1: "09:00", 2: "10:00", 3: "11:00"}


class Rules:
    """`ir.rule` as far as `portal_rule` uses it."""

    def __init__(self, rules):
        self.rules, self.made = rules, []

    def sudo(self):
        return self

    def search(self, domain):
        ((_, _, model), (_, _, _groups)) = domain
        return [r for r in self.rules if r.model == model]

    def search_count(self, domain):
        return len(self.search(domain))

    def create(self, vals):
        self.made.append(vals)
        return SimpleNamespace(ids=[90 + len(self.made)])


def test_lines_have_the_portal_rules_of_what_they_belong_to():
    rules = Rules(
        [
            SimpleNamespace(model="x.contract", domain_force=" [('partner_id', '=', user.id)] "),
            SimpleNamespace(model="x.contract.ruled", domain_force="[('id', '=', 1)]"),
        ]
    )
    names = {"x.contract.line": 7, "x.contract.ruled": 8}
    k = kept(ir__rule=rules, ir__model=SimpleNamespace(_get_id=names.get))
    k.env.ref = lambda xid: SimpleNamespace(id=3, ids=[3])
    said = []
    k.made = lambda *args: said.append(args)
    k.portal_rule("x.contract", "contract_id", "x.contract.line", "x.contract.ruled")
    (rule,) = rules.made  # the model that has rules of its own keeps those
    assert (rule["model_id"], rule["groups"]) == (7, [(6, 0, [3])])
    assert rule["domain_force"] == "[('contract_id', 'any', [('partner_id', '=', user.id)])]"
    assert said == [("ir.rule", [91], "access of portal users in an open app")]
