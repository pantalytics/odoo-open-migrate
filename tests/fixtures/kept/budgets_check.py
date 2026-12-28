from datetime import date

Budget = env["crossovered.budget"]
budgets = {b.name: b for b in Budget.search([])}
names = ["All 2025", "Budget 2024", "Costs 2025", "Costs 2025, first", "Sales 2025"]
assert sorted(budgets) == names, sorted(budgets)


def lines(name):
    return budgets[name].crossovered_budget_line_ids.sorted("id")


assert {b.name: (b.budget_type, b.state) for b in budgets.values()} == {
    "Budget 2024": ("both", "validate"), "Costs 2025": ("expense", "confirm"),
    "Costs 2025, first": ("expense", "revised"), "Sales 2025": ("revenue", "done"),
    "All 2025": ("both", "draft"),
}  # fmt: skip
assert lines("Budget 2024").mapped("planned_amount") == [-5000]
assert lines("Costs 2025").mapped("planned_amount") == [700, 300], "costs are positive now"
one = lines("Costs 2025")[0]
plan = env["account.analytic.plan"].search([("name", "=", "Regions")])._column_name()
assert (one.account_id.id, one[plan].id) == (901, 903), "each plan has its own account"
assert lines("Sales 2025")[plan].id == 903 and not lines("Sales 2025").account_id
assert not lines("Costs 2025").general_budget_id, "no position is made up"
assert budgets["Costs 2025"].pan_revised_id == budgets["Costs 2025, first"]
assert budgets["Costs 2025"].pan_revision == 1
# The app gave every employee every right on analytic items. Nobody had that.
analytic = env.ref("analytic.group_analytic_accounting")
assert analytic not in env.ref("base.group_user").all_implied_ids
clerk = env["res.users"].create({"name": "Clerk", "login": "clerk@budget.example.com"})
assert not env["account.analytic.line"].with_user(clerk).has_access("read")
assert any("Analytic Accounting was off" in n for n in said), said
assert "Budget lines without an analytic account: 1 not carried." in said, said

reports = {b.name: b for b in env["mis.budget.by.account"].search([])}
assert sorted(reports) == ["Long plan (2022)", "Long plan (2024)", "Year plan"], sorted(reports)
year = reports["Year plan"]
assert (year.date_from, year.date_to) == (date(2025, 1, 1), date(2025, 2, 28))
assert sorted(year.item_ids.mapped("balance")) == [-950, -900, 400], "as in the ledger"
assert year.pan_profit == 1450 and len(year.pan_line_ids) == 2 and year.state == "confirmed"
env.cr.rollback()
