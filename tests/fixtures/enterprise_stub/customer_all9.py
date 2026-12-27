"""One customer with every app, part 9: appointments, hours that are approved and invoiced, and
worksheets of jobs and of maintenance. check_services.py says what must come out of it."""

soon = datetime.combine(today + timedelta(days=6), datetime.min.time())
quiet = {"no_mail_to_attendees": True, "dont_notify": True, "mail_create_nolog": True}

# ---- appointments: advice by a person, a table, one that nobody may book any more
for who, right in ((sky, "manager"), (rowan, "user")):
    who.write({GROUPS: [(4, env.ref(f"appointment.group_appointment_{right}").id)]})
sky.write({GROUPS: [(4, env.ref("base.group_partner_manager").id)]})  # may change contacts too
subject = new("appointment.question", name="About what?", question_type="select", sequence=1)
subjects = {
    n: new("appointment.answer", name=n, question_id=subject.id) for n in ("Bread", "Ovens")
}
detail = new("appointment.question", name="Tell us more", question_type="text", sequence=2)
day_before = env["calendar.alarm"].search([("alarm_type", "=", "email")], limit=1)
advice = new(
    "appointment.type", name="Oven advice", category="recurring", is_published=True,
    appointment_tz="Europe/Amsterdam", appointment_duration=0.75, slot_creation_interval=0.25,
    schedule_based_on="users", is_date_first=True, max_schedule_days=30, allow_guests=True,
    message_intro="<p>Bring a loaf</p>", staff_user_ids=[(6, 0, (rowan | sky).ids)],
    question_ids=[(6, 0, (subject | detail).ids)], reminder_ids=[(6, 0, day_before.ids)],
)  # fmt: skip
advice.message_post(body="Opened in spring")
for weekday in "1234567":
    new("appointment.slot", appointment_type_id=advice.id, slot_type="recurring", weekday=weekday,
        start_hour=9, end_hour=17)  # fmt: skip
corner = new("appointment.resource", name="Corner table", capacity=4, shareable=True)
tasting = new(
    "appointment.type", name="Tasting", category="recurring", appointment_tz="Europe/Amsterdam",
    schedule_based_on="resources", is_auto_assign=True, manage_capacity=True, active=False,
    resource_ids=[(6, 0, corner.ids)],
)  # fmt: skip
shared = new("appointment.invite", short_code="oven-advice", access_token="demo-invite",
             appointment_type_ids=[(6, 0, advice.ids)],
             resources_choice="all_assigned_resources")  # fmt: skip


def meet(name, start, hours, kind, status, host=rowan, **more):
    event = env["calendar.event"].with_context(**quiet).create(
        {
            "name": name, "start": start, "stop": start + timedelta(hours=hours),
            "user_id": host.id, "partner_ids": [(6, 0, (host.partner_id | kim).ids)],
            "appointment_type_id": kind.id, "appointment_status": status,
            "appointment_booker_id": kim.id, **more,
        }
    )  # fmt: skip
    event.access_token = f"meeting-{event.id}"
    return event


coming = meet("Kim about ovens", soon + timedelta(hours=9), 0.75, advice, "booked",
              appointment_invite_id=shared.id, alarm_ids=[(6, 0, day_before.ids)])  # fmt: skip
coming.message_post(body="Moved once already")
new("appointment.answer.input", calendar_event_id=coming.id, appointment_type_id=advice.id,
    question_id=subject.id, value_answer_id=subjects["Ovens"].id, partner_id=kim.id)  # fmt: skip
new("appointment.answer.input", calendar_event_id=coming.id, appointment_type_id=advice.id,
    question_id=detail.id, value_text_box="It stays cold", partner_id=kim.id)  # fmt: skip
meet("Kim asks", soon + timedelta(hours=12), 0.75, advice, "request", host=sky)
meet("Kim was there", soon - timedelta(days=20), 0.75, advice, "attended")
meet("Kim stayed away", soon - timedelta(days=21), 0.75, advice, "no_show")
meet("Kim called off", soon + timedelta(hours=14), 0.75, advice, "cancelled").active = False
table = meet("Tasting with four", soon - timedelta(days=30), 2, tasting, "attended",
             appointment_resource_ids=[(6, 0, corner.ids)])  # fmt: skip
new("appointment.booking.line", calendar_event_id=table.id, appointment_type_id=tasting.id,
    appointment_resource_id=corner.id, capacity_reserved=4, capacity_used=4)  # fmt: skip

# ---- hours: two invoiced, one approved, one not yet; only approved ones are invoiced
for who, right in ((sky, "approver"), (rowan, "user")):
    who.write({GROUPS: [(4, env.ref(f"hr_timesheet.group_hr_timesheet_{right}").id)]})
Param = env["ir.config_parameter"].sudo()
Param.set_param("sale.invoiced_timesheet", "approved")
Param.set_param("stand_in.timesheet_min_duration", "15")
Param.set_param("stand_in.timesheet_rounding", "15")
company.write({"timesheet_mail_employee_allow": True})
teaching = new(
    "product.product", name="Baking lessons", type="service", list_price=80,
    service_policy="delivered_timesheet", service_tracking="task_in_project", taxes_id=False,
)  # fmt: skip
lessons = new("sale.order", partner_id=bakery.id, client_order_ref="LESSONS",
              order_line=[(0, 0, {"product_id": teaching.id, "product_uom_qty": 10,
                                  "tax_ids" if V >= 19 else "tax_id": False})])  # fmt: skip
lessons.order_line.write({"price_unit": 80, "discount": 0})  # whatever price list there is
lessons.action_confirm()
lesson = lessons.order_line.task_id


def hours(name, amount, days, approved):
    return new("account.analytic.line", name=name, project_id=lesson.project_id.id,
               task_id=lesson.id, employee_id=hands.id, unit_amount=amount, validated=approved,
               date=today - timedelta(days=days))  # fmt: skip


hours("Lesson 1", 2, 8, True)
env.flush_all()
bill = lessons._create_invoices()
bill.action_post()
assert (bill.amount_untaxed, lessons.order_line.qty_invoiced) == (160, 2), bill.amount_untaxed
hours("Lesson 2", 1.25, 7, True)
hours("Lesson 3", 1, 0, False)
hands.write(
    {"last_validated_timesheet_date": today - timedelta(days=7), "timesheet_manager_id": sky.id}
)
env.flush_all()
env.invalidate_all()
assert (lessons.order_line.qty_delivered, lessons.order_line.qty_to_invoice) == (3.25, 1.25)

# ---- worksheets: a design is a model with a field per question, drawn by hand
Fields, View = env["ir.model.fields"], env["ir.ui.view"]


def design(name, code, about, link, questions, arch):
    kind = new("ir.model", name=name, model=code, state="manual")

    def add(model, field, label, ttype, **more):
        return new("ir.model.fields", model_id=model.id, name=field, ttype=ttype,
                   field_description=label, state="manual", **more)  # fmt: skip

    add(kind, link, "Of", "many2one", relation=about, on_delete="cascade", required=True)
    for field, label, ttype, more in questions:
        if ttype == "one2many":
            line = new("ir.model", name=f"{name} line", model=f"{code}_line", state="manual")
            add(line, "x_of", "Sheet", "many2one", relation=code, on_delete="cascade")
            add(line, "x_part", "Part", "char")
            add(line, "x_pieces", "Pieces", "integer")
            more = {"relation": line.model, "relation_field": "x_of"}
        add(kind, field, label, ttype, **more)
    form = new("ir.ui.view", name=f"{name} form", model=code, type="form", arch=arch)
    paper = new("ir.ui.view", name=f"{name} report", type="qweb", key=f"stand_in.{code}",
                arch="<t><p t-esc=\"worksheet and 'x'\"/></t>")  # fmt: skip
    opens = new("ir.actions.act_window", name=name, res_model=code, view_mode="form")
    new("ir.model.access", name=code, model_id=kind.id, perm_read=True, perm_write=True,
        group_id=env.ref("base.group_user").id)  # fmt: skip
    template = new("worksheet.template", name=name, model_id=kind.id, res_model=about,
                   report_view_id=paper.id, action_id=opens.id)  # fmt: skip
    return template, form


sheet, form = design(
    "Oven sheet", "x_project_task_worksheet_template_7", "project.task", "x_project_task_id",
    [
        ("x_hot", "Gets hot", "boolean", {}),
        ("x_degrees", "Degrees", "float", {}),
        ("x_state", "Condition", "selection", {"selection_ids": [
            (0, 0, {"value": "a", "name": "Good", "sequence": 1}),
            (0, 0, {"value": "b", "name": "Worn", "sequence": 2})]}),
        ("x_until", "Checked until", "date", {}),
        ("x_when", "Switched on", "datetime", {}),
        ("x_serial", "Serial number", "char", {}),
        ("x_notes", "Remarks", "html", {}),
        ("x_helper", "Helped by", "many2one", {"relation": "res.partner"}),
        ("x_parts", "Parts used", "one2many", {}),
        ("x_photo", "Photo", "binary", {}),
        ("x_signed", "Baker", "binary", {}),
        ("x_paper", "Certificate", "binary", {}),
    ],
    '<form><sheet><group string="Before"><field name="x_serial"/><field name="x_hot"/></group>'
    '<group string="After"><field name="x_degrees"/><field name="x_state"/><field name="x_until"/>'
    '<field name="x_when"/><field name="x_helper"/><field name="x_parts"/><field name="x_notes"/>'
    '<field name="x_photo" widget="image"/><field name="x_paper"/>'
    '<field name="x_signed" widget="signature"/></group></sheet></form>',
)  # fmt: skip
new("ir.ui.view", name="Studio on the sheet", model=form.model, inherit_id=form.id, type="form",
    mode="extension", arch='<xpath expr="//field[@name=\'x_serial\']" position="before">'
    '<field name="x_state" position="move"/></xpath>')  # fmt: skip
visits.write({"allow_worksheets": True, "worksheet_template_id": sheet.id})
yearly = env["project.task"].search([("name", "=", "Yearly service")])
(job | yearly).write({"worksheet_template_id": sheet.id})
filled = new(
    form.model, x_project_task_id=yearly.id, x_name="Yearly service", x_hot=True, x_degrees=231.5,
    x_state="b", x_until=today + timedelta(days=300), x_when=now, x_serial="OV-12",
    x_notes="<p>Clean the fan</p>", x_helper=kim.id, x_photo=PNG, x_signed=PNG,
    x_paper=base64.b64encode(b"%PDF-1.4 stand-in"),
    x_parts=[(0, 0, {"x_part": "Fuse", "x_pieces": 2}), (0, 0, {"x_part": "Door", "x_pieces": 1})],
)  # fmt: skip
file("loose on the sheet.txt", b"a loose file", filled)
of_oven, _form = design(
    "Dough mixer sheet", "x_maintenance_request_worksheet_1", "maintenance.request", "x_request_id",
    [("x_oil", "Oil", "boolean", {})], '<form><field name="x_oil"/></form>',
)  # fmt: skip
mixer = new("maintenance.request", name="Mixer squeaks", worksheet_template_id=of_oven.id)
new(_form.model, x_request_id=mixer.id, x_oil=True)
env.cr.commit()
print("CUSTOMER all ok")
