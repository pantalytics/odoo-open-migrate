"""Enterprise's budgets into Open Accounting (`pan_accounting_budget_analytic`).

    crossovered_budget (to 17)   the same three tables in OCA's account_budget_oca. Costs are
                                 negative there, which here is a budget for Both
    budget_analytic (from 18)    crossovered.budget: for revenue or for expenses, with an account
                                 for each analytic plan, its status and the version it revises

The columns of the plans have the same names on both sides: they are Community's own.
"""

from collections import defaultdict

from odoo import Command

quiet = "tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack"
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
companies = kept.alive("res.company", env["res.company"].search([]).ids)


def company_of(row):
    return row["company_id"] if row.get("company_id") in companies else min(companies)


STATE = {"draft": "draft", "confirmed": "confirm", "revised": "revised", "canceled": "cancel"}
STATE["done"] = "done"


def post(name, accounts, company):
    """A budgetary position: OCA's name for the accounts a budget line is about."""
    vals = {"name": name, "company_id": company, "account_ids": [Command.set(accounts)]}
    return env["account.budget.post"].with_company(company).create(vals).id


def positions():
    names = sorted(c for c in kept.columns("account_budget_rel") if c.endswith("_id"))
    left = next((c for c in names if c.startswith("budget")), None)
    right = next((c for c in names if c != left), None)
    return kept.pairs("account_budget_rel", left, right) if left and right else {}


def budget(row, kind, state, lines):
    users = kept.alive("res.users", {row.get("user_id")})
    new = env["crossovered.budget"].create({
        "name": kept.text(row["name"]) or "/", "company_id": company_of(row), "state": state,
        "date_from": row["date_from"], "date_to": row["date_to"], "budget_type": kind,
        "creating_user_id": next(iter(users), env.uid),
        "crossovered_budget_line_ids": [Command.create(line) for line in lines],
    })  # fmt: skip
    kept.stamp(new, [row])
    return new.id


def load_old_budgets():
    """Up to 17.0: Enterprise and OCA have the same three tables."""
    pairs = positions()
    alive = kept.alive("account.account", {a for some in pairs.values() for a in some})
    posts = {}
    for row in kept.todo("account_budget_post"):
        accounts = [a for a in pairs.get(row["id"], []) if a in alive]
        if accounts:
            posts[row["id"]] = post(kept.text(row["name"]), accounts, company_of(row))
    kept.moved("account.budget.post", "account.budget.post", posts)
    kept.carried("account_budget_post", list(posts))
    rows = kept.todo("crossovered_budget")
    items, lines, left = kept.todo("crossovered_budget_lines"), defaultdict(list), 0
    analytic = kept.alive("account.analytic.account", {r.get("analytic_account_id") for r in items})
    for row in items:
        if row.get("general_budget_id") not in posts:
            left += 1  # OCA wants a position on every line
            continue
        account = row.get("analytic_account_id")
        lines[row["crossovered_budget_id"]].append({
            "general_budget_id": posts[row["general_budget_id"]],
            "analytic_account_id": account if account in analytic else False,
            "date_from": row["date_from"], "date_to": row["date_to"],
            "paid_date": row.get("paid_date"), "planned_amount": row.get("planned_amount") or 0.0,
        })  # fmt: skip
    if left:
        kept.note(f"Budget lines without a budgetary position: {left} not carried.")
    new = {r["id"]: budget(r, "both", r["state"], lines[r["id"]]) for r in rows}
    placed = [r["id"] for r in items if r.get("general_budget_id") in posts]
    kept.carried("crossovered_budget_lines", placed)
    kept.chatter("crossovered.budget", "crossovered.budget", new)
    kept.carried("crossovered_budget", list(new))


def load_analytic_budgets():
    rows, items = kept.todo("budget_analytic"), defaultdict(list)
    lines = kept.todo("budget_line")
    theirs = [c for c in kept.columns("budget_line") if c == "account_id" or c.startswith("x_plan")]
    plans = [p for p in env["crossovered.budget.lines"]._get_plan_fnames() if p in theirs]
    alive = kept.alive("account.analytic.account", {r.get(p) for r in lines for p in theirs})
    for row in lines:
        items[row.get("budget_analytic_id")].append(row)
    new, both, gone, lost = {}, 0, 0, 0
    for row in rows:
        kind, make = row.get("budget_type") or "expense", []
        both += kind == "both"
        for item in items[row["id"]]:
            accounts = {p: item[p] for p in plans if item.get(p) in alive}
            gone += any(item.get(p) in alive for p in set(theirs) - set(plans))
            if not accounts:
                lost += 1  # a line has to be about something
                continue
            make.append({
                **accounts,
                "date_from": item.get("date_from") or row["date_from"],
                "date_to": item.get("date_to") or row["date_to"],
                "planned_amount": float(item.get("budget_amount") or 0),
            })  # fmt: skip
            kept.carried("budget_line", [item["id"]])
        new[row["id"]] = budget(row, kind, STATE.get(row.get("state"), "draft"), make)
    revised = kept.pointing("budget_analytic", "budget.analytic", "parent_id")
    before = {r["id"]: r.get(revised) for r in kept.rows("budget_analytic")} if revised else {}
    for old, now in new.items():
        first, depth = before.get(old), 0
        if first in new:
            env["crossovered.budget"].browse(now).pan_revised_id = new[first]
            while first and depth < len(before):
                first, depth = before.get(first), depth + 1
            env["crossovered.budget"].browse(now).pan_revision = depth
    if gone:
        kept.note(f"Budget lines with an account of an analytic plan that is gone: {gone}. They "
                  "have their other accounts.")  # fmt: skip
    if lost:
        kept.note(f"Budget lines without an analytic account: {lost} not carried.")
    if both:
        kept.note(f"Budgets for revenue and expenses together: {both}. Their amounts are as they "
                  "were; expenses count as negative here, so check the sign.")  # fmt: skip
    kept.chatter("budget.analytic", "crossovered.budget", new)
    kept.carried("budget_analytic", list(new))


def employees_stay():
    """The app switches Analytic Accounting on for every employee, as the setting does. That group
    may read and change every analytic item: who had no such right does not get it by a move."""
    group, everyone = env.ref("analytic.group_analytic_accounting"), env.ref("base.group_user")
    cr.execute(
        f"SELECT 1 FROM {kept.SCHEMA}.employee_groups WHERE name = %s",
        ("analytic.group_analytic_accounting",),
    )
    if cr.fetchone() or group not in everyone.implied_ids:
        return
    everyone.implied_ids = [Command.unlink(group.id)]
    kept.note("Analytic Accounting was off, so it is off here too. Switch it on in the settings "
              "to see the analytic accounts on a budget: it is then on for every "
              "employee.")  # fmt: skip


load_old_budgets()
load_analytic_budgets()
employees_stay()
