"""One customer with every app: runs after customer.py in the same `odoo shell` (try_enterprise.py
`--all`), so the two share their names. Every name is invented. What must come out of it is in
tests/fixtures/enterprise_stub/check_all.py, by the same names."""

import io
import json
from datetime import date, datetime, timedelta

from dateutil.relativedelta import relativedelta
from odoo.release import version_info
from reportlab.pdfgen import canvas

V = version_info[0]
today = date.today()
month = today.replace(day=1)
GROUPS = "group_ids" if V >= 19 else "groups_id"
silent = {"tracking_disable": True, "no_reset_password": True, "mail_create_nosubscribe": True}
env = env(context=dict(env.context, **silent))
Files = env["ir.attachment"]
company = env.company


def new(model, /, **values):
    return env[model].create(values)


def pdf(*pages):
    out = io.BytesIO()
    page = canvas.Canvas(out)
    for text in pages:
        page.drawString(80, 700, text)
        page.showPage()
    page.save()
    return out.getvalue()


def file(name, raw, record=None, **more):
    about = {"res_model": record._name, "res_id": record.id} if record else {}
    return Files.create({"name": name, "raw": raw, **about, **more})


def at(record, **columns):
    """What create() and write() keep to themselves."""
    env.flush_all()
    names = ", ".join(f'"{c}" = %s' for c in columns)
    env.cr.execute(
        f'UPDATE "{record._table}" SET {names} WHERE id = ANY(%s)',
        [*columns.values(), list(record.ids)],
    )
    env.invalidate_all()


def user(login, name, groups, **more):
    refs = [env.ref(g).id for g in ("base.group_user", *groups)]
    values = {"name": name, "login": login, "password": login, "email": f"{login}@all.example.com"}
    return new("res.users", **values, **{GROUPS: [(6, 0, refs)]}, **more)


# ---- people, a second company
branch = new("res.company", name="South Branch")
of_all = "helpdesk.group_helpdesk documents.group_documents industry_fsm.group_fsm sign.group_sign"
sky = user("sky", "Sky Lead", [f"{g}_manager" for g in of_all.split()])
sky.company_ids = [(4, branch.id)]
rowan = user("rowan", "Rowan Clerk", [f"{g}_user" for g in of_all.split()])
lou = user("lou", "Lou Nothing", [])
left = user("left", "Jo Left", [f"{g}_user" for g in of_all.split()])
bakery = new(
    "res.partner", name="Bäckerei “Zum Ofen” & <Co> 🥖", is_company=True, email="a@oven.example.com"
)
kim = new("res.partner", name="Kim O'Baker", parent_id=bakery.id, email="kim@oven.example.com")
gone = new("res.partner", name="Closed Shop", email="gone@shop.example.com", active=False)
portal = new(
    "res.users",
    name="Pat Portal",
    login="pat",
    password="pat",
    email="pat@oven.example.com",
    **{GROUPS: [(6, 0, env.ref("base.group_portal").ids)]},
)
portal.partner_id.parent_id = bakery
todo = "mail.mail_activity_data_todo"

# ---- helpdesk: tickets with a gap in their ids, or a wrong link would look right
env["helpdesk.ticket"].create([{"name": f"Deleted {i}"} for i in range(5)]).unlink()
Stage = env["helpdesk.stage"]
waiting = new("helpdesk.stage", name="Waiting", sequence=5)
stages = env.ref("helpdesk.stage_new") | waiting | env.ref("helpdesk.stage_done")
alias_of = env["ir.model"]._get_id("helpdesk.ticket")
address = new("mail.alias", alias_name="repairs-in", alias_model_id=alias_of)
repairs = new(
    "helpdesk.team",
    name="Repairs / Workshop",
    member_ids=[(6, 0, (rowan | left).ids)],
    stage_ids=[(6, 0, stages.ids)],
    use_alias=True,
    alias_id=address.id,
    use_sla=True,
    use_rating=True,
    auto_assignment=True,
    assign_method="balanced",
    ticket_properties=[{"name": "a1b2c3d4e5f60718", "type": "char", "string": "Serial"}],
)
inside = new(
    "helpdesk.team",
    name="Only invited",
    privacy_visibility="invited_internal",
    member_ids=[(6, 0, sky.ids)],
    stage_ids=[(6, 0, stages.ids)],
)
south = new(
    "helpdesk.team", name="South desk", company_id=branch.id, stage_ids=[(6, 0, stages.ids)]
)
question = new("helpdesk.ticket.type", name="Question")
urgent = new("helpdesk.tag", name="Urgent!", color=4)
sla = new("helpdesk.sla", name="Answer in 4 hours", team_id=repairs.id, stage_id=waiting.id)
sla.write({"priority": "1", "time": 4.0, "tag_ids": [(6, 0, urgent.ids)]})
oven, secret, archived, orphan, abroad = env["helpdesk.ticket"].create(
    [
        {
            "name": 'Oven "Größe 9" stays cold <b>',
            "ticket_ref": "00020",
            "team_id": repairs.id,
            "stage_id": waiting.id,
            "ticket_type_id": question.id,
            "tag_ids": [(6, 0, urgent.ids)],
            "partner_id": kim.id,
            "partner_name": "Kim O'Baker",
            "partner_email": "kim@oven.example.com",
            "user_id": rowan.id,
            "priority": "1",
            "kanban_state": "blocked",
            "description": "<p>It does not heat.</p>",
            "properties": {"a1b2c3d4e5f60718": "SN-0001"},
        },
        {"name": "Between us", "ticket_ref": "00021", "team_id": inside.id, "user_id": sky.id},
        {"name": "Put away", "ticket_ref": "00022", "team_id": repairs.id, "active": False},
        {"name": "Nobody left", "ticket_ref": "00023", "team_id": repairs.id, "user_id": left.id},
        {"name": "From the south", "ticket_ref": "00024", "team_id": south.id},
    ]
)
(secret | archived | orphan | abroad).write({"stage_id": stages[0].id})
orphan.partner_id = gone
new(
    "helpdesk.sla.status",
    ticket_id=oven.id,
    sla_id=sla.id,
    sla_stage_id=waiting.id,
    deadline=datetime.now() + timedelta(days=2),
)
oven.message_post(body="Is it plugged in?", message_type="comment", author_id=rowan.partner_id.id)
oven.message_subscribe((kim | rowan.partner_id).ids)
oven.activity_schedule(todo, summary="Order a fuse", user_id=rowan.id)
orphan.activity_schedule(todo, summary="Who takes this?", user_id=left.id)
note = file("fuse.txt", b"a fuse", oven)
# what the customer made: two fields on a ticket, and what was done about an approval
for name, kind, more in (
    ("x_machine_id", "many2one", {"relation": "res.partner"}),
    ("x_floor", "char", {}),
):
    new(
        "ir.model.fields",
        name=name,
        field_description=name[2:].title(),
        model_id=env["ir.model"]._get_id("helpdesk.ticket"),
        ttype=kind,
        state="manual",
        **more,
    )
oven.write({"x_machine_id": kim.id, "x_floor": "Second"})
new(
    "mail.message",
    model="res.partner",
    res_id=kim.id,
    message_type="notification",
    body="Approval done",
    mail_activity_type_id=env.ref("approvals.mail_activity_data_approval").id,
)
new(
    "rating.rating",
    res_model_id=env["ir.model"]._get_id("helpdesk.ticket"),
    res_id=orphan.id,
    rating=3,
    consumed=True,
    partner_id=gone.id,
    rated_partner_id=left.partner_id.id,
)

# ---- products, an order, an invoice matched with the bank
income = env["account.account"].search(
    [("account_type", "=", "income"), *env["account.account"]._check_company_domain(company)]
    if V >= 17
    else [("account_type", "=", "income"), ("company_id", "=", company.id)],
    limit=1,
)
service = new("product.product", name="Repair hour", type="service", list_price=80, taxes_id=False)
plan_product = new(
    "product.product", name="Care plan", type="service", list_price=50, taxes_id=False
)
plan_product.product_tmpl_id.recurring_invoice = True


def order(partner, product, quantity, price, confirm=True):
    line = {"product_id": product.id, "product_uom_qty": quantity, "price_unit": price}
    made = new("sale.order", partner_id=partner.id, order_line=[(0, 0, line)])
    if confirm:
        made.action_confirm()
    return made


repair = order(bakery, service, 3, 80)
oven.sale_order_id = repair


def bill(partner, amount, days, kind="out_invoice", post=True):
    line = {"name": "Work", "quantity": 1, "price_unit": amount, "account_id": income.id}
    made = new(
        "account.move",
        move_type=kind,
        partner_id=partner.id,
        invoice_date=today - timedelta(days=days),
        invoice_date_due=today - timedelta(days=days - 14),
        invoice_line_ids=[(0, 0, {**line, "tax_ids": [(6, 0, [])]})],
    )
    if post:
        made.action_post()
    return made


def receivable(move):
    return move.line_ids.filtered(lambda x: x.account_id.account_type == "asset_receivable")


matched, late, very_late = bill(bakery, 240, 20), bill(bakery, 99, 45), bill(gone, 12.5, 90)
bank = env["account.journal"].search(
    [("type", "=", "bank"), ("company_id", "=", company.id)], limit=1
)
line = new(
    "account.bank.statement.line",
    journal_id=bank.id,
    date=today,
    payment_ref="OVEN 240",
    partner_id=bakery.id,
    amount=240,
)
open_line = new(
    "account.bank.statement.line", journal_id=bank.id, date=today, payment_ref="?", amount=7
)
_liquid, suspense, _other = line._seek_for_lines()
account = receivable(matched).account_id
suspense.with_context(skip_account_move_synchronization=True, skip_readonly_check=True).write(
    {"account_id": account.id, "partner_id": bakery.id}
)
(suspense | receivable(matched)).reconcile()
assert matched.payment_state in ("paid", "in_payment"), matched.payment_state

# ---- follow-up, a batch of payments, a fiscal year
first = new("account_followup.followup.line", name="First Reminder", delay=15)
second = new("account_followup.followup.line", name="Second Reminder", delay=30)
receivable(late).followup_line_id = first
receivable(very_late).followup_line_id = second
bakery.followup_reminder_type = "manual"
bakery.followup_responsible_id = sky
bakery.followup_next_action_date = today + timedelta(days=7)
payments = env["account.payment"].create(
    [
        {
            "payment_type": "inbound",
            "partner_type": "customer",
            "partner_id": bakery.id,
            "amount": amount,
            "journal_id": bank.id,
        }
        for amount in (11, 22)
    ]
)
payments.action_post()
batch = new(
    "account.batch.payment",
    name="BATCH/IN/0007",
    date=today,
    state="sent",
    batch_type="inbound",
    journal_id=bank.id,
    payment_ids=[(6, 0, payments.ids)],
)
batch.message_post(body="Sent to the bank")
new(
    "account.fiscal.year",
    name="Long first year",
    date_from=date(today.year - 3, 10, 1),
    date_to=date(today.year - 2, 12, 31),
)
print("CUSTOMER part 1")
