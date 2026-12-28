"""What must have come out of customer_all*.py, in `odoo shell` on the result. Every line that is
not so is printed; `CHECK ok` when all are. Run it before the first change in the result, and for
a 16.0 backup with `SOURCE = "16.0"` in front."""

import base64
import json
from datetime import timedelta

env = env(context=dict(env.context, active_test=False))
wrong = []


def check(what, is_, must=True):
    if is_ != must:
        wrong.append(f"{what}: {is_!r}, not {must!r}")


def one(model, name, field="name"):
    found = env[model].search([(field, "=", name)])
    if len(found) != 1:
        wrong.append(f"{model} {name}: {len(found)} of them")
    return found[:1]


def says(record, text):
    return text in "".join(record.message_ids.mapped("body"))


def sees(user, records):
    model = env[records._name].with_user(user).with_context(active_test=False)
    return sorted(model.search([("id", "in", records.ids)]).mapped("display_name"))


user = {u.login: u for u in env["res.users"].search([])}
rowan, sky, lou, left, pat = (user[n] for n in ("rowan", "sky", "lou", "left", "pat"))
bakery = env["res.partner"].search([("email", "=", "a@oven.example.com")])
kim, gone = one("res.partner", "Kim O'Baker"), one("res.partner", "Closed Shop")
check("the odd name", bakery.name, "Bäckerei “Zum Ofen” & <Co> 🥖")
branch = one("res.company", "South Branch")

# ---- our modules that belong beside one of Community's, though no app of Enterprise asks for them
beside = ("pan_rental_repair", "pan_rental_loyalty", "pan_rental_pos", "pan_quality_mrp",
          "pan_shop_floor_quality", "pan_plm_quality")  # fmt: skip
there = env["ir.module.module"].search([("name", "in", beside), ("state", "=", "installed")])
check("beside", set(beside) - set(there.mapped("name")), set())

# ---- helpdesk
Ticket = env["helpdesk.ticket"]
oven = one("helpdesk.ticket", 'Oven "Größe 9" stays cold <b>')
orphan, secret = one("helpdesk.ticket", "Nobody left"), one("helpdesk.ticket", "Between us")
shipped = env["ir.model.data"].search([("model", "=", "helpdesk.ticket")]).mapped("res_id")
check("tickets", len(Ticket.search([("id", "not in", shipped)])), 17)  # demo data of OCA's
check("ticket number", (oven.number, secret.number), ("00020", "00021"))
check("ticket partner", oven.partner_id, kim)
check("ticket user", oven.user_id, rowan)
check("ticket stage", oven.stage_id.name, "Waiting")
check("ticket tag", oven.tag_ids.name, "Urgent!")
check("ticket type", oven.category_id.name, "Question")
check("ticket properties", dict(oven.properties), {"a1b2c3d4e5f60718": "SN-0001"})
check("ticket chatter", says(oven, "Is it plugged in?"))
check("own fields", (oven.x_machine_id, oven.x_floor), (kim, "Second"))
approved = env["mail.message"].search([("body", "ilike", "Approval done")])
check("what was done", approved.mail_activity_type_id.with_context(lang="en_US").name, "Approval")
check("ticket followers", {kim, rowan.partner_id} <= set(oven.message_partner_ids))
check("ticket activity", oven.activity_ids.mapped("summary"), ["Order a fuse"])
check("ticket of one who left", (orphan.user_id, orphan.partner_id), (left, gone))
check("its rating", orphan.rating_ids.mapped("rating"), [3.0])
check("its activity", orphan.activity_ids.user_id, left)
check("ticket order", oven.sale_order_ids.partner_id, bakery)
check("ticket hours", oven.timesheet_ids.mapped("unit_amount"), [0.5])
check("ticket put away", one("helpdesk.ticket", "Put away").active, False)
check("other company", one("helpdesk.ticket", "From the south").company_id, branch)
repairs = one("helpdesk.ticket.team", "Repairs / Workshop")
check("team address", repairs.alias_name, "repairs-in")
check("team members", set(repairs.user_ids), {rowan, left})
check("time to answer", oven.ticket_sla_ids.sla_id.name, "Answer in 4 hours")
check("sees tickets", "Between us" in " ".join(sees(rowan, Ticket.search([]))), False)
check("no app, no tickets", lou.has_group("helpdesk_mgmt.group_helpdesk_user_own"), False)
fresh = Ticket.create({"name": "New one", "description": "x", "team_id": repairs.id})
check("numbers go on", int("".join(c for c in fresh.number if c.isdigit())) > 24)

# ---- accounting
lathe, bench = one("account.asset", "Lathe"), one("account.asset", "Bench")
lines = lathe.depreciation_line_ids.filtered(lambda x: x.type == "depreciate")
check("asset lines", (len(lines), len(lines.filtered("move_check"))), (10, 3))
check("asset value", lathe.value_residual, 700.0)
check("asset profile", lathe.profile_id.name, "Machines, 5 years")
check("asset activity", lathe.activity_ids.mapped("summary"), ["Oil it"])
check("asset chatter", says(lathe, "Bought second hand"))
profile = env["account.account"].search([("asset_profile_id", "!=", False)]).asset_profile_id
check("a bill makes an asset", profile, lathe.profile_id)
check("asset draft", bench.state, "draft")
check(
    "draft entries",
    env["account.move"].search_count([("ref", "like", "Lathe "), ("state", "=", "draft")]),
    0,
)
bank_line = one("account.bank.statement.line", "OVEN 240", "payment_ref")
check("bank matched", bank_line.is_reconciled)
invoice = env["account.move"].search(
    [("amount_total", "=", 240), ("move_type", "=", "out_invoice")]
)
invoice = invoice.filtered(lambda m: m.partner_id == bakery)
check("invoice paid", invoice.payment_state in ("paid", "in_payment"))
check("reminders", sorted(env["credit.control.line"].search([]).mapped("level")), [1, 2])
check("by hand", (bakery.manual_followup, bakery.payment_responsible_id), (True, sky))
batch = one("account.payment.order", "BATCH/IN/0007")
check("batch", (batch.payment_count, says(batch, "Sent to the bank")), (2, True))
budget = one("crossovered.budget", "Costs")
check("budget", budget.crossovered_budget_line_ids.mapped("planned_amount"), [1200.0])
check("fiscal year", bool(one("account.fiscal.year", "Long first year")))

# ---- subscriptions
contracts = env["contract.contract"].search([])
check("contracts", len(contracts), 3)
check("prices", sorted(contracts.contract_line_ids.mapped("price_subtotal")), [50.0, 50.0, 100.0])
check("nothing invoices", env.ref("contract.contract_cron_for_invoice").active, False)
check("closed", contracts.filtered("is_terminated").terminate_reason_id.name, "Moved away")
for model in ("contract.line", "contract.modification"):
    check(f"{model} in the portal", len(env[model].with_user(pat).search([])), 0)
contracts[:1].message_subscribe(pat.partner_id.ids)
seen = env["contract.line"].with_user(pat).search([])
check("lines of their own contract", seen, contracts[:1].contract_line_ids)

# ---- field service
Order = env["fsm.order"]
job, service = (
    one("fsm.order", "Fix the oven on site", "pan_title"),
    one("fsm.order", "Yearly service", "pan_title"),
)
check("jobs", Order.search_count([]), 3)
check("job task", job.project_task_id.name, "Fix the oven on site")
check("job ticket", job.ticket_id if "ticket_id" in job else None, oven)
check("job people", "Rowan Clerk" in job.person_ids.mapped("name"))
check("job done", (service.signed_by, bool(service.signature)), ("Kim", True))
Hours = env["account.analytic.line"]
idle = Hours.search([("name", "=", "Nothing yet")])
check("no clock runs", (len(idle), idle.filtered("date_time")), (2, Hours))
check("job hours", sum(service.project_task_id.timesheet_ids.mapped("unit_amount")), 1.5)
check("task chatter", says(job.project_task_id, "Bring a ladder"))

# ---- documents
File, Folder = env["dms.file"], env["dms.directory"]


def content(name, about=None):
    found = File.search([("name", "=", name)])
    check(f"file {name}", len(found), 1)
    raw = base64.b64decode(found[:1].content or b"")
    if about is not None:
        check(f"{name} is about", found[:1].pan_record_ref, about)
    return raw


signed = one("sign.oca.request", "Contract Kim")
check("fuse", content("fuse.txt", oven), b"a fuse")
check("lathe", content("manual lathe.txt", lathe), b"how to turn")
check("site", content("site.txt", job.project_task_id), b"round the back")
check("order", content("order.txt", oven.sale_order_ids), b"order")
check("payslip", content("payslip march.txt", File.pan_record_ref), b"net 2000")
check("signed file", content("Contract Kim.pdf", signed)[:4], b"%PDF")
check("cheap", content("price list.txt"), b"cheap")
check("dear", content("price list(1).txt"), b"dear")
check("old", content("old.txt"), b"old")
for name in (
    "fuse.txt",
    "Contract Kim.pdf",
    "site.txt",
    "order.txt",
):  # who opens the file reads it
    check(f"{name} for all", bool(one("dms.file", name).with_user(rowan).content))
own = one("dms.file", "price list.txt")
check(
    "file owner", (own.pan_owner_id, own.pan_partner_id, own.tag_ids.name), (rowan, bakery, "2025")
)
check("file chatter", says(own, "Still right?"))
check("file activity", own.activity_ids.mapped("summary"), ["Check the prices"])
check("address", one("dms.file", "Handbook").pan_url, "https://docs.example.com")
check("tree", one("dms.directory", "Bills - 2025").parent_id.name, "Finance")
all_files = File.search([])
hidden = {"salaries.txt", "payslip march.txt", "south.txt"}
for who in (rowan, lou, pat, left):
    check(f"{who.login} opens", hidden & set(sees(who, all_files)), set())
check("sky opens", hidden <= set(sees(sky, all_files)))
check(
    "the ticket keeps its file",
    oven.attachment_ids.filtered(lambda a: a.name == "fuse.txt").raw,
    b"a fuse",
)
check(
    "files on the ticket",
    sorted(set(oven.attachment_ids.mapped("name"))),
    ["fuse.txt", "wages.txt"],
)

# ---- sign
check("requests", env["sign.oca.request"].search_count([]), 3)
check("signed", (signed.state, len(signed.signer_ids.filtered("signed_on"))), ("2_signed", 2))
check("signed pdf", base64.b64decode(signed.pan_signed_pdf or b"")[:4], b"%PDF")
if signed.record_ref:  # 19.0 on: before, a request had no record
    check("contract is about", signed.record_ref, oven)
    check("half way is about", one("sign.oca.request", "Half way").record_ref, lathe)
check("half way", one("sign.oca.request", "Half way").state, "1_draft")
template = one("sign.oca.template", "Contract.pdf")
check("template", (len(template.item_ids), template.pan_tag_ids.name), (4, "NDA"))
check("no mail", env["mail.mail"].search_count([("model", "=like", "sign.%")]), 0)

# ---- knowledge
Page = env["document.page"]
check(
    "diary",
    (sees(rowan, one("document.page", "Diary")), sees(lou, one("document.page", "Diary"))),
    (["Diary"], []),
)
text = one("document.page", "📘 Handbook")  # no text of its own: a category only
ovens = one("document.page", "Ovens")
check("link", f'/odoo/document.page/{text.id}"' in ovens.content)
check("page chatter", says(text, "Who keeps this up to date?"))

# ---- dashboards
board = one("spreadsheet.dashboard", "Our week")
book = json.dumps(board.get_spreadsheet_data())
# The changes of a spreadsheet before 18.0 are kept in an older format (dashboards.py): as it was
# last saved, with a remark.
changed = globals().get("SOURCE") not in ("16.0", "17.0")
check("dashboard", "change 1" in book and "change 2" in book, changed)
sheet = one("spreadsheet.spreadsheet", "Budget 2025")
check("sheet", "change 2" in json.dumps(sheet.get_spreadsheet_data()), changed)
check("sheet owner", sheet.owner_id, sky)
check("quote sheet", bool(one("spreadsheet.spreadsheet", "Quote sheet")))

# ---- marketing automation
welcome, old = (
    one("automation.configuration", "Welcome, reader"),
    one("automation.configuration", "Old welcome"),
)
about = one("automation.configuration", "Ask about tickets")
check("campaigns", (welcome.state, old.state, old.active), ("done", "done", False))
check("campaign of", (welcome.pan_user_id, welcome.field_id.name), (rowan, "email_normalized"))
either, mine = (one("automation.configuration", n) for n in ("Readers or bakers", "My readers"))


def fit(campaign):
    there = campaign._pan_env()
    domain = campaign._pan_domain(there, joining=True)
    return sorted(there[campaign.model].search(domain).mapped("name"))


readers = [f"Reader {n}" for n in range(1, 5)]
check("campaign lists", (welcome | either | mine | old).pan_mailing_list_ids.ids, [])
check("all contacts", [c.pan_all_contacts for c in (welcome, either, mine, old)], [0, 1, 0, 1])
check("who fits", (fit(welcome), fit(either)), (readers, ["No reader", *readers]))
check("its opt-outs", welcome._pan_lists().mapped("name"), ["Readers"])
check("the user in a filter", (mine.editable_domain, fit(mine)), ("[(0, '=', 1)]", []))
check("may start it", rowan.has_group("mass_mailing.group_mass_mailing_user"))
steps = {s.name: s for s in welcome.automation_step_ids}
hello, news, note = (steps.get(n) for n in ("Hello reader", "More for you", "Note them"))
check("the tree", (news.parent_id, note.parent_id, news.trigger_type), (hello, hello, "mail_open"))
check("its delay", (news.trigger_interval, news.trigger_interval_type), (1, "days"))
check("its mail", (hello.pan_mailing_id.subject, hello.pan_mailing_id.state), (hello.name, "draft"))
check("figures", (hello.pan_sent_count, hello.pan_opened_count), (2, 1))
old_hello = old.automation_step_ids
check(
    "a shared mail",
    old_hello.pan_mailing_id != hello.pan_mailing_id and old_hello.pan_sent_count,
    1,
)
texts = one("automation.configuration", "Text them")
text = texts.automation_step_ids.filtered(lambda s: s.trigger_type == "start")
check("texts", (text.step_type, text.pan_mailing_id.mailing_type), ("sms", "sms"))
check("text figures", (text.pan_sent_count, text.pan_bounced_count), (2, 1))
check("text clicked", (texts.automation_step_ids - text).trigger_type, "sms_click")
Did = env["automation.record.step"]
had = Did.search([("configuration_id", "=", welcome.id)])
check("activities had", len(had), 7)
check("still planned", len(had.filtered(lambda d: d.state == "scheduled")), 4)
asked = env["automation.record"].search([("configuration_id", "=", about.id)])
tickets_asked = Ticket.browse(asked.mapped("res_id"))
check("tickets asked", set(tickets_asked), {oven, secret})

# ---- planning
planned = env["pan.planning.shift"].search([("role_id.name", "=", "Oven shift")])  # no demo data
check("shifts", len(planned), 8)
mondays = planned.filtered(lambda s: s.note == "Every Monday")
check("a repeat", (len(mondays), len(mondays.repeat_id)), (4, 1))
draft, swap = (
    planned.filtered(lambda s, n=n: s.note == n) for n in ("Not told yet", "Who takes this?")
)
check("a draft", (draft.state, draft.allocated_hours), ("draft", 4.25))
check("a swap", (swap.state, swap.employee_id.name), ("published", "Robin Oven"))
check("its role", swap.role_id.name, "Oven shift")
check("open shift", bool(planned.filtered(lambda s: s.note == "Open shift").employee_id), False)
site = one("project.task", "Fix the oven on site")
check("project and task", (mondays.project_id, mondays.task_id), (site.project_id, site))
check("not sent again", (mondays.sent_task_id, any(mondays.mapped("sent_start"))),
      (site.browse(), False))  # fmt: skip
values = mondays.repeat_id.shift_values
check("the next one", (values["project_id"], values["task_id"]), (site.project_id.id, site.id))
moved = planned.filtered("to_resend")
check("changed", (moved.note, moved.sent_project_id), ("Moved to noon", site.project_id))
check("its order", moved.sale_order_id, oven.sale_order_ids)
check("its line", moved.sale_line_id, oven.sale_order_ids.order_line)
row = env["pan.planning.schedule"].search([("shift_id", "=", moved.id)])
row = row.with_user(lou).search([("id", "=", row.id)])
check("employee sees it", (row.start, row.note, row.allocated_hours, row.task_id),
      (moved.start, "Moved to noon", 8.5, moved.task_id))  # fmt: skip
check("plans", rowan.has_group("pan_planning.group_manager"))
check("does not plan", lou.has_group("pan_planning.group_manager"), False)

# ---- barcode
strict = env["stock.picking.type"].search([("pan_barcode_extra", "=", "refuse")])
check("strict receipt", (len(strict), strict.pan_barcode_all, strict.code), (1, False, "incoming"))

# ---- approvals
Asked = env["pan.approval.request"]
waits, ordered = one(Asked._name, "LAP/0006", "number"), one(Asked._name, "LAP/0007", "number")
check("waits", (waits.state, waits.amount, waits.user_id), ("submitted", 1899.95, lou))
answers = {a.user_id: a.state for a in waits.approver_ids}
check("answers", answers, {sky: "approved", rowan: "pending"})
check("its history", says(waits, "It fell in the dough"))
check("its file", waits.file_ids.mapped("raw"), [b"1899.95"])
asks = env.ref("pan_approvals.mail_activity_type_approval")
check("still asked", [(a.user_id, a.activity_type_id) for a in waits.activity_ids], [(rowan, asks)])
check("ordered", ordered.line_ids.purchase_line_ids.order_id.partner_id.name, "Laptop Store")
check("vendor", ordered.line_ids.vendor_id.name, "Laptop Store")
fair, moon = one(Asked._name, "To the fair"), one(Asked._name, "To the moon")
check("in order", (fair.in_order, moon.state), (True, "refused"))
check("approval rights", [u.has_group(f"pan_approvals.group_pan_approvals_{g}") for u, g in (
    (sky, "manager"), (rowan, "officer"), (rowan, "manager"), (lou, "officer"))],
    [True, True, False, False])  # fmt: skip
check("nobody was mailed", env["mail.mail"].search_count([("model", "=", Asked._name)]), 0)

# ---- nothing left hanging
env.cr.execute("SELECT count(*) FROM pg_namespace WHERE nspname = 'oom_enterprise'")
check("schema gone", env.cr.fetchone()[0], 0)
for table, column in (
    ("ir_attachment", "res_model"),
    ("mail_message", "model"),
    ("mail_followers", "res_model"),
    ("mail_activity", "res_model"),
    ("rating_rating", "res_model"),
):
    env.cr.execute(f"SELECT DISTINCT {column} FROM {table} WHERE {column} IS NOT NULL")
    check(f"models in {table}", [m for (m,) in env.cr.fetchall() if m not in env], [])
for model, column, target in (
    ("ir.attachment", "res_model", "res_id"),
    ("mail.message", "model", "res_id"),
    ("mail.activity", "res_model", "res_id"),
    ("mail.followers", "res_model", "res_id"),
):
    for kind, ids in (
        env[model]
        .sudo()
        ._read_group(
            [(target, ">", 0), (column, "like", "%.%"), (column, "not like", "ir.%")],
            [column],
            [f"{target}:array_agg"],
        )
    ):
        lost = set(ids) - set(env[kind].browse(set(ids)).exists().ids)
        check(f"{model} of a {kind} that is not there", sorted(lost), [])
# ---- every scheduled action of the open apps can run
# ---- rental: every order as it was, and then it goes on (last: this changes the database)
rent = {n: one("sale.order", f"RENT/{n}") for n in range(1, 7)}
drill, seat, tent = (one("product.product", f"Hire {n}") for n in ("drill", "bench", "tent"))
company, yard = env["res.company"].browse(1), one("stock.location", "At customers")
shelf = env["stock.warehouse"].search([("company_id", "=", 1)], limit=1).lot_stock_id
now = env.cr.now()


def there(product, place):
    found = [("product_id", "=", product.id), ("location_id", "=", place.id)]
    return sum(env["stock.quant"].search(found).mapped("quantity"))


def free(product, day):
    first = now + timedelta(days=day)
    return product._pan_get_free(first, first + timedelta(hours=1), company)[product]


def lots(line):
    return sorted(line.pan_lot_ids.mapped("name"))


check("rentals", [o.pan_rental_status for o in rent.values()],
      ["draft", "pickup", "return", "return", "returned", "cancel"])  # fmt: skip
check("rental amounts", [o.amount_untaxed for o in rent.values()],
      [51, 1002, 815.5, 1000, 187.5, 51])  # fmt: skip
check("rental late", [o.pan_is_late for o in rent.values()], [False] * 3 + [True] + [False] * 2)
check("rental period", (rent[3].pan_rental_stop - rent[3].pan_rental_start).days, 7)
check("rental invoiced", [o.invoice_status for o in (rent[3], rent[5])], ["invoiced"] * 2)
held = {
    x: [(y.qty_delivered, y.pan_qty_returned, y.pan_qty_out) for y in rent[x].order_line]
    for x in (2, 3, 4)
}
check("rental goods", held, {
    2: [(0, 0, 0), (0, 0, 0)], 3: [(3, 1, 2), (10, 4, 6)], 4: [(5, 0, 5), (1, 0, 1)],
})  # fmt: skip
check("rental numbers", [lots(rent[n].order_line[0]) for n in (1, 2, 3)],
      [["DRILL-8"], ["DRILL-5", "DRILL-6"], ["DRILL-1", "DRILL-2", "DRILL-3"]])  # fmt: skip
check("late costs", rent[5].order_line[1].pan_cost_of_id, rent[5].order_line[0])
check("rental price", drill.product_tmpl_id.pan_rental_price_ids.mapped("price"), [25.5])
check("season", tent.product_tmpl_id.pan_rental_price_ids.period_id.mapped("name"), ["Season"])
check("rental company", [company[f] for f in (
    "pan_late_price_day", "pan_rental_location_id", "pan_closed_sun", "pan_rental_min_duration",
    "pan_rental_min_unit", "pan_rental_tz")], [40, yard, True, 2, "day", "Europe/Brussels"])  # fmt: skip
places = [there(p, place) for p in (drill, seat) for place in (shelf, yard)]
check("rented goods are where they were", places, [6, 2, 29, 11])
check("rental transfer", rent[2].order_line.move_ids.mapped("state"), ["cancel"])
check("nothing reserved", sum(env["stock.quant"].search([
    ("product_id", "=", drill.id)]).mapped("reserved_quantity")), 0)  # fmt: skip
check("free now", [free(p, 0.1) for p in (drill, seat)], [6, 29])
check("free after", [free(p, 30) for p in (drill, seat)], [8, 40])
one_lot = {
    x.name: {"lot_id": x.id} for x in env["stock.lot"].search([("product_id", "=", drill.id)])
}
hire, seats = rent[3].order_line
rent[3]._pan_hand_over("return", [(hire, 1, one_lot["DRILL-1"]), (hire, 1, one_lot["DRILL-3"]),
                                  (seats, 6, {})])  # fmt: skip
check("all back", (rent[3].pan_rental_status, there(drill, yard), there(seat, yard)),
      ("returned", 0, 5))  # fmt: skip
rent[4]._pan_hand_over("return", [(line, line.pan_qty_out, {}) for line in rent[4].order_line])
check("late one back", (rent[4].pan_rental_status, there(seat, shelf)), ("returned", 40))
costs = rent[4].order_line.filtered(lambda x: x.pan_cost_kind == "late")
check("with late costs", (len(costs), costs.product_id.name), (2, "Late return"))
bill = rent[4]._create_invoices()
bill.action_post()
check("and invoiced", bill.amount_untaxed, rent[4].amount_untaxed)
rent[2]._pan_hand_over("pickup", [(rent[2].order_line[0], 1, one_lot[n])
                                  for n in ("DRILL-5", "DRILL-6")])  # fmt: skip
check("picked up once", (there(drill, shelf), there(drill, yard)), (6, 2))
rent[1].action_confirm()
check("a quotation goes on", rent[1].pan_rental_status, "pickup")
env.flush_all()
print("\n".join(["CHECK wrong " + w for w in wrong] or ["CHECK ok"]))
env.cr.rollback()
