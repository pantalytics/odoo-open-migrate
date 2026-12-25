from datetime import date, timedelta

today = date.today()
Policy, Line = env["credit.control.policy"], env["credit.control.line"]
company = env["res.company"].browse(1)
policy = company.credit_policy_id
assert policy.name == "Payment Follow-up" and Policy.search_count([("name", "=", policy.name)]) == 1
levels = policy.level_ids.sorted("level")
assert levels.mapped(lambda x: (x.name, x.level, x.delay_days, x.channel)) == [
    ("First Reminder", 1, 15, "email"), ("Second Reminder", 2, 30, "email"), ("Letter", 3, 60, "letter")]  # fmt: skip
sent = Line.search([])
assert sorted((x.invoice_id.id, x.level, x.state) for x in sent) == [
    (9001, 1, "sent"),
    (9002, 2, "sent"),
    (9005, 1, "sent"),
]
due = {x.invoice_id.id: (x.amount_due, x.balance_due) for x in sent}
assert due == {9001: (100, 100), 9002: (200, 200), 9005: (60, 40)}, due  # in the invoice's currency
one = env["res.partner"].browse(901)
assert one.payment_responsible_id.id == 2 and one.payment_next_action_date == today + timedelta(
    days=7
)
assert not one.manual_followup and env["res.partner"].browse(902).manual_followup
of_17 = env["res.partner"].browse(903)  # its values were rows of ir_property
assert (of_17.manual_followup, of_17.payment_responsible_id.id) == (True, 2)
assert of_17.payment_next_action_date == today + timedelta(days=7)

Order = env["account.payment.order"]
orders = {o.name: o for o in Order.search([])}
assert sorted(orders) == ["BATCH/IN/2024/0001", "BATCH/OUT/2024/0001", "BATCH/OUT/2024/0001 (4)"], (
    sorted(orders)
)
out = orders["BATCH/OUT/2024/0001"]
assert (out.state, out.payment_type, out.payment_ids.ids, out.payment_count) == (
    "uploaded",
    "outbound",
    out.payment_ids.ids,
    2,
)
assert sorted(out.payment_ids.ids) == [9001, 9002] and out.total_company_currency == 100
assert out.payment_file_name == "sct.xml" and b"Document" in out.payment_file_id.raw
assert out.date_generated == date(2024, 2, 3) and str(out.create_date) == "2024-02-03 08:00:00"
assert "Uploaded by hand" in "".join(out.message_ids.mapped("body"))
assert not env["account.payment"].browse(9004).payment_order_id, "a draft batch: only its payment"
assert set(env["account.payment"].browse([9001, 9002, 9003]).mapped("state")) == {"in_process"}
assert not out.payment_method_line_id.active, "nobody can choose the old batches' method"

Budget = env["crossovered.budget"]
budgets = {b.name: b for b in Budget.search([])}
assert sorted(budgets) == ["Budget 2024", "Costs 2025", "Sales 2025", "Year plan"], sorted(budgets)


def amounts(name):
    return budgets[name].crossovered_budget_line_ids.sorted("id").mapped("planned_amount")


assert amounts("Budget 2024") == [-5000] and budgets["Budget 2024"].state == "validate"
assert amounts("Costs 2025") == [-700, -300] and budgets["Costs 2025"].state == "validate"
assert amounts("Sales 2025") == [2500] and budgets["Sales 2025"].state == "done"
assert amounts("Year plan") == [900, 950, -400]
assert set(
    budgets["Costs 2025"].crossovered_budget_line_ids.general_budget_id.account_ids.mapped(
        "internal_group"
    )
) == {"expense"}
plan = budgets["Year plan"].crossovered_budget_line_ids.sorted("id")
assert (plan[1].date_from, plan[1].date_to) == (date(2025, 2, 1), date(2025, 2, 28))
assert budgets["Costs 2025"].crossovered_budget_line_ids.analytic_account_id.ids == [901, 902]
assert not env["mail.mail"].search_count([]), "no mail"

# the next run sends the next level, not the first one again
run = env["credit.control.run"].create({"date": today})
run.generate_credit_lines()
new = {x.invoice_id.id: x.level for x in run.line_ids}
assert new == {9001: 2, 9005: 2}, (new, "902 is reminded by hand")
env["res.partner"].browse(902).manual_followup = False
run = env["credit.control.run"].create({"date": today})
run.generate_credit_lines()
new = {x.invoice_id.id: x.level for x in run.line_ids}
assert new == {9001: 2, 9005: 2, 9002: 3, 9004: 1}, new
env.cr.execute("""SELECT count(*) FROM (SELECT account_id, sum(balance) b FROM account_move_line GROUP BY 1) t
    FULL JOIN oom_enterprise.test_totals o USING (account_id) WHERE t.b IS DISTINCT FROM o.balance""")
assert env.cr.fetchone()[0] == 0, "no account changed by a cent"
env.cr.rollback()
