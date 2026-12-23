# ---- assets: ids that OCA's own assets will not have
env["account.asset"].create([{"name": f"Deleted {i}"} for i in range(4)]).unlink()


def ledger(kind, code, name):
    where = [("account_type", "=", kind)]
    where += (
        env["account.account"]._check_company_domain(company)
        if V >= 17
        else [("company_id", "=", company.id)]
    )
    found = env["account.account"].search(where, limit=1)
    return found or new("account.account", account_type=kind, code=code, name=name)


fixed = ledger("asset_fixed", "150999", "Machines")
worn = new("account.account", account_type="asset_fixed", code="151999", name="Machines, worn")
cost = ledger("expense_depreciation", "630999", "Depreciation")
misc = env["account.journal"].search(
    [("type", "=", "general"), ("company_id", "=", company.id)], limit=1
)
accounts = {
    "account_asset_id": fixed.id,
    "account_depreciation_id": worn.id,
    "account_depreciation_expense_id": cost.id,
    "journal_id": misc.id,
}
workshop = new("account.asset.group", name="Workshop")
machines = new(
    "account.asset", name="Machines, 5 years", state="model", method_number=5, **accounts
)
if "asset_model_ids" in fixed:
    fixed.asset_model_ids = machines
else:
    fixed.asset_model = machines
fixed.create_asset = "draft"
start = month - relativedelta(months=3)
lathe = new(
    "account.asset",
    name="Lathe",
    state="open",
    model_id=machines.id,
    asset_group_id=workshop.id,
    method="linear",
    method_number=10,
    method_period="1",
    prorata_computation_type="none",
    acquisition_date=start,
    prorata_date=start,
    original_value=1000,
    book_value=700,
    **accounts,
)
bench = new(
    "account.asset",
    name="Bench",
    state="draft",
    method="linear",
    method_number=3,
    acquisition_date=month,
    prorata_date=month,
    prorata_computation_type="none",
    original_value=300,
    book_value=300,
    **accounts,
)
for i in range(10):
    day = start + relativedelta(months=i + 1, days=-1)
    move = new(
        "account.move",
        move_type="entry",
        date=day,
        journal_id=misc.id,
        ref=f"Lathe {i + 1}",
        asset_id=lathe.id,
        asset_move_type="depreciation",
        depreciation_value=100,
        line_ids=[
            (0, 0, {"account_id": cost.id, "name": "Lathe", "debit": 100, "credit": 0}),
            (0, 0, {"account_id": worn.id, "name": "Lathe", "debit": 0, "credit": 100}),
        ],
    )
    if i < 3:
        move.action_post()
lathe.message_post(body="Bought second hand")
file("manual lathe.txt", b"how to turn", lathe)
lathe.activity_schedule(todo, summary="Oil it", user_id=sky.id)

# ---- budgets
Plan = env["account.analytic.plan"]  # up to 16.0 one is of a company
plan = Plan.search([], limit=1) if V >= 17 else Plan.create({"name": "Ours"})
marketing = new("account.analytic.account", name="Marketing", plan_id=plan.id)
year = {"date_from": date(today.year, 1, 1), "date_to": date(today.year, 12, 31)}
if V >= 18:
    budget = new("budget.analytic", name="Costs", budget_type="expense", state="confirmed", **year)
    new("budget.line", budget_analytic_id=budget.id, account_id=marketing.id, budget_amount=1200)
else:
    post = new("account.budget.post", name="Costs", account_ids=[(6, 0, cost.ids)])
    budget = new("crossovered.budget", name="Costs", state="validate", user_id=sky.id, **year)
    new(
        "crossovered.budget.lines",
        crossovered_budget_id=budget.id,
        general_budget_id=post.id,
        analytic_account_id=marketing.id,
        planned_amount=-1200,
        **year,
    )

# ---- subscriptions
moved = new("sale.order.close.reason", name="Moved away")
running, paused, closed = (order(bakery, plan_product, n, 50) for n in (2, 1, 1))
offer = order(kim, plan_product, 1, 60, confirm=False)
again = {"is_subscription": True, "start_date": month - relativedelta(months=6)}
if V >= 17:
    monthly = new("sale.subscription.plan", name="Monthly")
    quarter = new("sale.subscription.plan", name="Quarterly", billing_period_value=3)
    (running | paused | closed | offer).write({**again, "plan_id": monthly.id})
    running.subscription_state, paused.subscription_state = "3_progress", "4_paused"
    closed.subscription_state, offer.subscription_state = "6_churn", "1_draft"
    paused.plan_id = quarter
else:
    monthly = new("sale.temporal.recurrence", name="Monthly")
    quarter = new("sale.temporal.recurrence", name="Quarterly", duration=3)
    (running | paused | closed | offer).write({**again, "recurrence_id": monthly.id})
    for made, category in (
        (running, "progress"),
        (paused, "paused"),
        (closed, "closed"),
        (offer, "draft"),
    ):
        made.stage_id = new("sale.order.stage", name=category.title(), category=category)
    paused.recurrence_id = quarter
(running | paused).write({"next_invoice_date": month + relativedelta(months=1)})
closed.write({"end_date": month, "close_reason_id": moved.id})
new("sale.order.log", order_id=closed.id, event_type="2_churn", event_date=month)

# ---- field service: jobs on tasks, hours, a worksheet, one from a ticket
hands = new("hr.employee", name="Rowan Clerk", user_id=rowan.id)
visits = new("project.project", name="On-site visits", is_fsm=True, allow_timesheets=True)
stage = {
    n: new("project.task.type", name=n, project_ids=[(4, visits.id)], fold=n == "Finished")
    for n in ("To plan", "Finished")
}
now = datetime.now().replace(microsecond=0)
job, finished, unplanned = env["project.task"].create(
    [
        {
            "name": "Fix the oven on site",
            "project_id": visits.id,
            "stage_id": stage["To plan"].id,
            "partner_id": kim.id,
            "user_ids": [(6, 0, (rowan | left).ids)],
            "planned_date_begin": now + timedelta(days=1),
            "date_deadline": now + timedelta(days=1, hours=2),
            "helpdesk_ticket_id": oven.id,
        },
        {
            "name": "Yearly service",
            "project_id": visits.id,
            "stage_id": stage["Finished"].id,
            "partner_id": bakery.id,
            "user_ids": [(6, 0, rowan.ids)],
            "planned_date_begin": now - timedelta(days=9),
            "date_deadline": now - timedelta(days=9) + timedelta(hours=1),
            "fsm_done": True,
            "worksheet_signed_by": "Kim",
            "worksheet_signature": PNG,
        },
        {
            "name": "Not planned yet",
            "project_id": visits.id,
            "stage_id": stage["To plan"].id,
            "partner_id": False,
        },
    ]
)
job.message_post(body="Bring a ladder")
file("site.txt", b"round the back", job)
new(
    "account.analytic.line",
    name="Serviced",
    project_id=visits.id,
    task_id=finished.id,
    employee_id=hands.id,
    unit_amount=1.5,
    date=today - timedelta(days=9),
)
for _n in range(2):  # opened and left without hours
    new(
        "account.analytic.line",
        name="Nothing yet",
        project_id=visits.id,
        task_id=finished.id,
        employee_id=hands.id,
        unit_amount=0,
        date=today,
    )
new(
    "account.analytic.line",
    name="On the phone about the oven",
    account_id=marketing.id,
    employee_id=hands.id,
    unit_amount=0.5,
    helpdesk_ticket_id=oven.id,
    date=today,
)
new("timer.timer", timer_start=now, res_model="project.task", res_id=job.id, user_id=rowan.id)

# ---- payroll: nothing takes it over
slip = new("hr.payslip", name="Slip March", user_id=rowan.id, net_wage=2000)
slip_file = file("payslip march.txt", b"net 2000", slip)
print("CUSTOMER part 2")
