# ---- planning: a week of shifts, one repeated, one of a person who left it to somebody else
rowan.write({GROUPS: [(4, env.ref("planning.group_planning_manager").id)]})
lou.write({GROUPS: [(4, env.ref("planning.group_planning_user").id)]})
baker = new("planning.role", name="Oven shift", color=4, sequence=3)
early = new("planning.slot.template", role_id=baker.id, start_time=6, end_time=14.5)
works = new("hr.employee", name="Robin Oven", user_id=lou.id, work_email="robin@all.example.com")
works.resource_id.write({"role_ids": [(6, 0, baker.ids)], "default_role_id": baker.id})
weekly = new(
    "planning.recurrency", company_id=company.id, repeat_unit="week", repeat_type="forever"
)
monday = datetime.combine(today - timedelta(days=today.weekday()), datetime.min.time())


def shift(day, note, state="published", hour=6, **more):
    start = monday + timedelta(days=day, hours=hour)
    values = {
        "resource_id": works.resource_id.id,
        "employee_id": works.id,
        "user_id": lou.id,
        "company_id": company.id,
        "role_id": baker.id,
        "template_id": early.id,
        "allocated_hours": 8.5,
        "allocated_percentage": 100,
        "start_datetime": start,
        "end_datetime": start + timedelta(hours=8.5),
    }
    return new("planning.slot", name=note, state=state, **{**values, **more})


for week in range(4):
    shift(7 * week, "Every Monday", recurrency_id=weekly.id, project_id=visits.id, task_id=job.id)
weekly.last_generated_end_datetime = monday + timedelta(days=21, hours=14.5)
shift(2, "Not told yet", state="draft", allocated_hours=4.25, allocated_percentage=50)
shift(3, "Who takes this?", request_to_switch=True)
nobody = {"resource_id": False, "employee_id": False, "user_id": False}
shift(4, "Open shift", **nobody)
shift(5, "Moved to noon", hour=12, publication_warning=True, project_id=visits.id,
      sale_line_id=repair.order_line.id)  # fmt: skip
new("planning.planning", company_id=company.id, access_token="old-link", start_datetime=monday,
    end_datetime=monday + timedelta(days=7))  # fmt: skip

# ---- barcode: a strict receipt
receipts = env["stock.picking.type"].search([("code", "=", "incoming")], limit=1)
receipts.write(
    {
        "barcode_allow_extra_product": False,
        "barcode_validation_full": False,
        "restrict_put_in_pack": "mandatory",
        "restrict_scan_tracking_number": "mandatory",
    }
)

# ---- approvals: laptops with numbers and an order, and a trip that goes from one to the other
rowan.write({GROUPS: [(4, env.ref("approvals.group_approval_user").id)]})
sky.write({GROUPS: [(4, env.ref("approvals.group_approval_manager").id)]})
count_on = new("ir.sequence", name="Laptops", prefix="LAP/", padding=4, number_next=8)
laptops = new(
    "approval.category",
    name="Laptops & Co",
    approval_minimum=2,
    has_product="required",
    approval_type="purchase",
    automated_sequence=True,
    sequence_code="LAP/",
    sequence_id=count_on.id,
    company_id=company.id,
)
trips = new("approval.category", name="Trips", approver_sequence=True, has_period="required")
for kind, who, must in ((laptops, sky, True), (laptops, rowan, False), (trips, sky, True)):
    new("approval.category.approver", category_id=kind.id, user_id=who.id, required=must)
box = new("product.product", name="Laptop 14")
store = new("res.partner", name="Laptop Store")
price = new("product.supplierinfo", partner_id=store.id, product_tmpl_id=box.product_tmpl_id.id)
bought = new(
    "purchase.order",
    partner_id=store.id,
    order_line=[
        (0, 0, {"name": "Laptop 14", "product_id": box.id, "product_qty": 2, "price_unit": 9})
    ],
)


def ask(kind, name, status, answers, **more):
    asked = new(
        "approval.request",
        name=name,
        category_id=kind.id,
        request_owner_id=lou.id,
        company_id=company.id,
        request_status=status,
        date_confirmed=now - timedelta(days=2),
        **more,
    )
    for who, said, must in answers:
        new("approval.approver", request_id=asked.id, user_id=who.id, status=said, required=must)
        if said == "pending":
            kind_of = "approvals.mail_activity_data_approval"
            quiet = asked.with_context(mail_activity_quick_update=True)  # no mail
            quiet.activity_schedule(kind_of, user_id=who.id, date_deadline=today)
    return asked


waits = ask(laptops, "LAP/0006", "pending", [(sky, "approved", True), (rowan, "pending", False)],
            amount=1899.95, reason="<p>Mine is broken</p>")  # fmt: skip
waits.message_post(body="It fell in the dough", message_type="comment")
file("quote.txt", b"1899.95", waits)
new(
    "approval.product.line",
    approval_request_id=waits.id,
    product_id=box.id,
    description="For Robin",
)
ordered = ask(
    laptops, "LAP/0007", "approved", [(sky, "approved", True), (rowan, "approved", False)]
)
new("approval.product.line", approval_request_id=ordered.id, product_id=box.id, quantity=2,
    description="Two laptops", seller_id=price.id, purchase_order_line_id=bought.order_line.id)  # fmt: skip
ask(trips, "To the fair", "pending", [(sky, "pending", True), (rowan, "waiting", False)],
    date_start=now, date_end=now + timedelta(days=2))  # fmt: skip
ask(trips, "To the moon", "refused", [(sky, "refused", True)])
env.cr.commit()
print("CUSTOMER all ok")
