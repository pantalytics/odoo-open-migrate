"""What must have come out of customer_all9.py, in `odoo shell` on the result: first as it was,
then the work goes on. Nothing is kept."""

import base64
from datetime import datetime, timedelta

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


def refused(what, call):
    try:
        with env.cr.savepoint():
            call()
    except Exception as error:
        return str(error)
    wrong.append(f"{what} was not refused")
    return ""


rowan, sky = one("res.users", "rowan", "login"), one("res.users", "sky", "login")
kim = one("res.partner", "Kim O'Baker")

# ---- appointments
Booking, Event = env["pan.appointment.booking"], env["calendar.event"]
advice, tasting = (one("pan.appointment.type", n) for n in ("Oven advice", "Tasting"))
check("advice", (advice.duration, advice.interval, advice.tz, advice.assign, advice.is_published),
      (0.75, 0.25, "Europe/Amsterdam", "time_first", True))  # fmt: skip
check("who advises", advice.user_ids, rowan | sky)
check("opening hours", len(advice.slot_ids), 7)
check("questions", advice.question_ids.mapped("name"), ["About what?", "Tell us more"])
check("told in spring", "Opened in spring" in "".join(advice.message_ids.mapped("body")))
check("tasting", (tasting.active, tasting.resource_ids.mapped("name")), (False, ["Corner table"]))
link = one("pan.appointment.invite", "oven-advice", "short_code")
check("the link", (link.type_ids, link.token), (advice, "demo-invite"))
check(
    "rights", [who.has_group("pan_appointments.group_user") for who in (sky, rowan)], [True, True]
)
check("no right on contacts", rowan.has_group("base.group_partner_manager"), False)
states = {
    "Kim about ovens": "booked", "Kim asks": "request", "Kim was there": "attended",
    "Kim stayed away": "no_show", "Kim called off": "cancelled", "Tasting with four": "attended",
}  # fmt: skip
bookings = {n: Booking.search([("event_id.name", "=", n)]) for n in states}
check("bookings", {n: b.mapped("state") for n, b in bookings.items()},
      {n: [state] for n, state in states.items()})  # fmt: skip
check("no meeting twice", [len(Event.search([("name", "=", n)])) for n in states], [1] * 6)
coming, asks, table = (bookings[n] for n in ("Kim about ovens", "Kim asks", "Tasting with four"))
check("the booking", (coming.partner_id, coming.user_id, coming.invite_id, coming.start),
      (kim, rowan, link, coming.event_id.start))  # fmt: skip
check("its answers", sorted(coming.answer_ids.mapped("value")), ["It stays cold", "Ovens"])
check("the table", (table.places, table.line_ids.resource_id.name), (4, "Corner table"))
check("the meeting's chatter",
      "Moved once already" in "".join(coming.event_id.message_ids.mapped("body")))  # fmt: skip
check("nobody was mailed", env["mail.mail"].search_count([("model", "=like", "pan.app%")]), 0)
coming.write({"start": coming.start + timedelta(hours=1), "stop": coming.stop + timedelta(hours=1)})
check("moved with its meeting", coming.event_id.start, coming.start)
asks.action_confirm()
check("confirmed", asks.state, "booked")
coming._cancel("Ill")
check("cancelled", (coming.state, coming.event_id.active), ("cancelled", False))
start = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=9)
fresh = Booking.create(
    {"type_id": advice.id, "start": start, "user_id": sky.id, "partner_id": kim.id}
)
check("booked again", (len(fresh.event_id), fresh.stop - start), (1, timedelta(minutes=45)))

# ---- hours
Hours = env["account.analytic.line"]
taught = {n: one("account.analytic.line", f"Lesson {n}") for n in (1, 2, 3)}
check("approved", [taught[n].pan_approval_state for n in taught], ["approved", "approved", "open"])
hands = taught[1].employee_id
today = taught[3].date
period = env["pan.timesheet.approval"].search([("employee_id", "=", hands.id)])
check("closed until", (len(period), period.date_to), (1, today - timedelta(days=7)))
check("approver", hands.pan_timesheet_approver_id, sky)
company = env["res.company"].browse(1)
check("timer in steps", (company.pan_timer_minimum, company.pan_timer_rounding), (15, 15))
check("reminded", (company.pan_remind_employee, company.pan_remind_approver), (True, False))
order = one("sale.order", "LESSONS", "client_order_ref")
item = order.order_line
check("to the minute", [taught[n].unit_amount for n in taught], [2, 1.25, 1])
check("the order", (item.qty_delivered, item.qty_invoiced, item.qty_to_invoice), (3.25, 2, 1.25))
check("only approved", company.pan_invoice_approved)
first = order.invoice_ids
check("the invoice", (first.amount_untaxed, taught[1].timesheet_invoice_id), (160, first))
timer = env["pan.timesheet.timer"].search([])
check("the clock runs", (len(timer), timer.user_id, timer.task_id.name),
      (1, rowan, "Fix the oven on site"))  # fmt: skip
check("from when it began", timer.started_on <= datetime.now() - timedelta(minutes=1))
env.cr.execute("UPDATE pan_timesheet_timer SET started_on = now() AT TIME ZONE 'UTC' - "
               "interval '50 minutes'")  # fmt: skip
env.invalidate_all()
before = Hours.search([])
env["pan.timesheet.timer"].with_user(rowan).stop_timer(timer.id)
stopped = Hours.search([]) - before
check("stopped", (stopped.unit_amount, stopped.task_id.name), (1, "Fix the oven on site"))
refused("an hour in a closed week", lambda: Hours.with_user(rowan).create(
    {"name": "Late", "project_id": taught[1].project_id.id, "task_id": taught[1].task_id.id,
     "employee_id": hands.id, "unit_amount": 1, "date": today - timedelta(days=8)}))  # fmt: skip
refused("another number of an approved hour",
        lambda: taught[2].with_user(rowan).write({"unit_amount": 9}))  # fmt: skip
second = order._create_invoices()
second.action_post()
check("the rest is invoiced", (second.amount_untaxed, taught[2].timesheet_invoice_id),
      (100, second))  # fmt: skip
check("the open one is not", (item.qty_to_invoice, taught[3].timesheet_invoice_id.ids), (0, []))
asked = taught[3].with_user(sky).action_pan_approve()
env[asked["res_model"]].with_user(sky).browse(asked["res_id"]).action_approve()
env.invalidate_all()
check("approved now", (taught[3].pan_approval_state, item.qty_delivered), ("approved", 4.25))
third = order._create_invoices()
check("and invoiced once", (third.amount_untaxed, item.qty_invoiced), (80, 4.25))
check("nothing is left", refused("a fourth invoice", order._create_invoices) != "")

# ---- worksheets
Order = env["fsm.order"]
done, job, unplanned = (
    one("fsm.order", n, "pan_title")
    for n in ("Yearly service", "Fix the oven on site", "Not planned yet")
)
template = one("pan.fsm.worksheet.template", "Oven sheet")
check("designs", env["pan.fsm.worksheet.template"].search_count([]), 1)
asked = template.question_ids.sorted("sequence").mapped("name")
check("its questions", asked, [
    "Before", "Condition", "Serial number", "Gets hot", "After", "Degrees", "Checked until",
    "Switched on", "Helped by", "Parts used", "Remarks", "Photo", "Baker"])  # fmt: skip
sheet = done.pan_worksheet_ids
got = {a.name: a for a in sheet.answer_ids}
check("filled in", {n: got[n].answer for n in ("Condition", "Serial number", "Gets hot",
      "Helped by", "Parts used", "Remarks", "Certificate")}, {
    "Condition": "Worn", "Serial number": "OV-12", "Gets hot": "Yes",
    "Helped by": kim.display_name, "Parts used": "Part: Fuse, Pieces: 2\nPart: Door, Pieces: 1",
    "Remarks": "Clean the fan", "Certificate": "Certificate"})  # fmt: skip
check("degrees", (got["Degrees"].value_number, got["Degrees"].number_filled), (231.5, True))
check("when", got["Switched on"].value_text[:2], "20")
check("pictures", (bool(got["Photo"].photo), bool(got["Baker"].signature)), (True, True))
files = env["ir.attachment"].search([("res_model", "=", "fsm.order"), ("res_id", "=", done.id)])
check("files", {f.name: f.raw for f in files if f.name in ("Certificate", "loose on the sheet.txt")},
      {"Certificate": b"%PDF-1.4 stand-in", "loose on the sheet.txt": b"a loose file"})  # fmt: skip
check("still to fill in", (job.pan_worksheet_ids.template_id, unplanned.pan_worksheet_ids.ids),
      (template, []))  # fmt: skip
paper = env.ref("pan_field_service.action_report_work_order")
page = paper._render_qweb_html(paper.report_name, done.ids)[0].decode()
check("the report", [w for w in ("Oven sheet", "OV-12", "231.5", "Clean the fan") if w not in page],
      [])  # fmt: skip
empty = {a.name: a.with_user(sky) for a in job.pan_worksheet_ids.answer_ids}
empty["Degrees"].write({"value_number": 220})
empty["Condition"].write({"choice_id": empty["Condition"].choice_ids[0].id})
empty["Baker"].write({"signature": base64.b64encode(
    base64.b64decode(got["Baker"].signature)), "signature_name": "Kim"})  # fmt: skip
check("filled in now", (empty["Condition"].answer, empty["Degrees"].filled_by_id), ("Good", sky))
kind = one("fsm.order.type", "On-site visits")
new = Order.create({"location_id": done.location_id.id, "type": kind.id})
check("a new job has it", new.pan_worksheet_ids.template_id, template)
check("the mixer", len(one("maintenance.request", "Mixer squeaks")), 1)
env.cr.execute("SELECT count(*) FROM ir_model WHERE model LIKE 'x_%worksheet%'")
check("no design is a model", env.cr.fetchone()[0], 0)
print("\n".join(["SERVICES wrong " + w for w in wrong] or ["SERVICES ok"]))
env.cr.rollback()
