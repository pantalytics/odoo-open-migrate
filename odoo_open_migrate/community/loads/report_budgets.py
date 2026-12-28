"""The budgets of Enterprise's financial reports into Open Accounting
(`pan_accounting_budget_financial`): an amount per account per month.

    account_report_budget        mis.budget.by.account, one per 24 months at most
    account_report_budget_item   mis.budget.by.account.item, as in the ledger

What the sign of an amount was is read from the budget itself. In the ledger, as here, revenue is
negative and an expense positive; an account with amounts of both signs says nothing sure.
"""

from collections import defaultdict

from dateutil.relativedelta import relativedelta

quiet = "tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack"
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
companies = kept.alive("res.company", env["res.company"].search([]).ids)


def company_of(row):
    return row["company_id"] if row.get("company_id") in companies else min(companies)


MONTHS = 24  # the most a budget has here


def periods(items):
    """The items per budget here: whole calendar years, two at a time when it is longer."""
    years = [i["date"].year for i in items]
    first = min(years)
    if max(years) - first < MONTHS // 12:
        return {None: items}
    out = defaultdict(list)
    for item in items:
        out[first + (item["date"].year - first) // 2 * 2].append(item)
    return out


def load_report_budgets():
    rows, items = kept.todo("account_report_budget"), defaultdict(list)
    for item in kept.todo("account_report_budget_item"):
        items[item["budget_id"]].append(item)
    alive = kept.alive(
        "account.account", {i["account_id"] for some in items.values() for i in some}
    )
    kind = {a.id: a.internal_group for a in env["account.account"].browse(alive)}
    new, mixed, empty = {}, 0, 0
    for row in rows:
        signs, some = defaultdict(set), [i for i in items[row["id"]] if i["account_id"] in alive]
        for item in some:
            if item.get("amount"):
                signs[kind[item["account_id"]]].add(item["amount"] > 0)
        if any(len(s) > 1 for k, s in signs.items() if k in ("income", "expense")):
            mixed += 1
            continue
        empty += not some
        for year, part in periods(some).items() if some else ():
            made = budget(row, year, part, kind)
            new.setdefault(row["id"], made.id)
        kept.carried("account_report_budget_item", [i["id"] for i in some])
    if mixed:
        kept.note(f"Budgets of the reports with amounts of both signs for one kind of account: "
                  f"{mixed} not carried, because the sign says nothing sure.")  # fmt: skip
    if empty:
        kept.note(f"Budgets of the reports without any amount: {empty} not carried.")
    kept.carried("account_report_budget", list(new))


def budget(row, year, items, kind):
    amounts = defaultdict(float)
    for item in items:
        amount, group = float(item.get("amount") or 0), kind[item["account_id"]]
        if group in ("income", "expense"):
            amount = -abs(amount) if group == "income" else abs(amount)
        amounts[item["account_id"], item["date"].replace(day=1)] += amount
    days, name = [day for _account, day in amounts], kept.text(row["name"]) or "/"
    made = env["mis.budget.by.account"].create({
        "name": f"{name} ({year})" if year else name, "company_id": company_of(row),
        "date_from": min(days), "date_to": max(days) + relativedelta(day=31), "state": "draft",
    })  # fmt: skip
    env["mis.budget.by.account.item"].create([
        {
            "budget_id": made.id, "account_id": account, "balance": amount,
            "date_from": day, "date_to": day + relativedelta(day=31),
        }
        for (account, day), amount in amounts.items()
    ])  # fmt: skip
    made.state = "confirmed"  # Enterprise has no status: a budget is in use
    kept.stamp(made, [row])
    return made


load_report_budgets()
