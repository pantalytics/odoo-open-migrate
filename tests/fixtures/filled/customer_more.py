"""The second half: runs after customer.py, in the same shell and with its names."""


@part
def projects():
    K["proj"] = mk(
        "project.project", name="Machine building", partner_id=K["p"][0].id, allow_timesheets=True
    )
    s = [
        env["project.task.type"].create({"name": n, "project_ids": [Command.link(K["proj"].id)]})
        for n in ("To do", "Busy", "Ready")
    ]
    s[2].fold = True
    K["task"] = env["project.task"]
    for i in range(9):
        K["task"] |= mk(
            "project.task",
            name=f"Task {i}",
            project_id=K["proj"].id,
            stage_id=s[i % 3].id,
            user_ids=[Command.set([admin.id])],
            description="<p>do it</p>",
            allocated_hours=8,
            planned_hours=8,
            date_deadline=today,
            priority="1" if i % 2 else "0",
        )
    mk("project.task", name="Subtask", project_id=K["proj"].id, parent_id=K["task"][0].id)
    K["task"][0].message_post(body="Important note")
    K["task"][0].message_subscribe(K["p"][:3].ids)
    mk("project.milestone", name="Delivery day", project_id=K["proj"].id, deadline=today)


@part
def recurring_task():
    K["proj"].write(vals("project.project", allow_recurring_tasks=True))
    mk(
        "project.task",
        name="Every week",
        project_id=K["proj"].id,
        recurring_task=True,
        repeat_interval=1,
        repeat_unit="week",
        repeat_type="forever",
        **({"mon": True} if SERIES < 17 else {}),
        date_deadline=today,
    )


@part
def timesheets():
    e = env["hr.employee"].search([("user_id", "=", admin.id)], limit=1) or mk(
        "hr.employee", name="Admin", user_id=admin.id
    )
    K["emp"] = mk(
        "hr.employee",
        name="Fitter One",
        work_email="fitter@example.com",
        work_phone="0201",
        mobile_phone="0611111111",
        job_title="Fitter",
    )
    for i in range(10):
        env["account.analytic.line"].create(
            {
                "name": f"Hours {i}",
                "project_id": K["proj"].id,
                "task_id": K["task"][i % 9].id,
                "employee_id": e.id,
                "unit_amount": 1.5 + i,
                "date": today,
            }
        )


@part
def hr():
    t = env["hr.leave.type"].search(
        [("requires_allocation", "=", "no" if SERIES < 19 else False)], limit=1
    )
    mk(
        "hr.leave",
        holiday_status_id=t.id,
        employee_id=K["emp"].id,
        request_date_from=today + datetime.timedelta(days=40),
        request_date_to=today + datetime.timedelta(days=41),
        date_from=datetime.datetime.combine(today + datetime.timedelta(days=40), datetime.time(8)),
        date_to=datetime.datetime.combine(today + datetime.timedelta(days=41), datetime.time(17)),
        name="Holiday",
    )


@part
def expense():
    e = env["hr.employee"].search([("user_id", "=", admin.id)], limit=1)
    pr = env["product.product"].search([("can_be_expensed", "=", True)], limit=1)
    mk(
        "hr.expense",
        name="Lunch",
        employee_id=e.id,
        product_id=pr.id,
        total_amount=25.0,
        total_amount_currency=25.0,
        date=today,
    )


@part
def attendance():
    mk(
        "hr.attendance",
        employee_id=K["emp"].id,
        check_in=datetime.datetime(2025, 1, 6, 8),
        check_out=datetime.datetime(2025, 1, 6, 17),
    )


@part
def calendar():
    env["calendar.event"].create(
        {
            "name": "Meeting",
            "start": datetime.datetime(2026, 1, 5, 9),
            "stop": datetime.datetime(2026, 1, 5, 10),
            "partner_ids": [Command.set(K["p"][:2].ids)],
        }
    )
    env["calendar.event"].create(
        {
            "name": "Week start",
            "start": datetime.datetime(2026, 1, 5, 9),
            "stop": datetime.datetime(2026, 1, 5, 10),
            "recurrency": True,
            "interval": 1,
            "rrule_type": "weekly",
            "mon": True,
            "end_type": "count",
            "count": 5,
        }
    )


@part
def activities():
    K["task"][1].activity_schedule(
        "mail.mail_activity_data_todo", summary="Call", date_deadline=today
    )


@part
def sequence():
    env["ir.sequence"].create(
        {"name": "Machines", "code": "x.machine", "prefix": "M/", "padding": 5, "number_next": 42}
    )


@part
def attachments():
    for r in (K["p"][0], K["task"][0], K["inv"][0], K["so"][0]):
        env["ir.attachment"].create(
            {
                "name": f"file-{r._name}.txt",
                "raw": b"content " + r._name.encode(),
                "res_model": r._name,
                "res_id": r.id,
            }
        )
    K["p"][
        0
    ].image_1920 = b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="


@part
def mrp():
    bom = env["mrp.bom"].create(
        {
            "product_tmpl_id": K["prod"][5].product_tmpl_id.id,
            "product_qty": 1,
            "bom_line_ids": [
                Command.create({"product_id": K["prod"][6].id, "product_qty": 2}),
                Command.create({"product_id": K["prod"][7].id, "product_qty": 3}),
            ],
        }
    )
    mo = env["mrp.production"].create(
        {"product_id": K["prod"][5].id, "product_qty": 4, "bom_id": bom.id}
    )
    mo.action_confirm()


@part
def repair():
    mk("repair.order", product_id=K["prod"][1].id, partner_id=K["p"][0].id, product_qty=1)


@part
def users():
    base, sale, pm = (
        env.ref("base.group_user"),
        env.ref("sales_team.group_sale_salesman"),
        env.ref("project.group_project_user"),
    )
    u = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "Sales person",
                "login": "sales@example.com",
                "password": "secret-123",
                G: [Command.set([base.id, sale.id])],
            }
        )
    )
    env["res.users"].with_context(no_reset_password=True).create(
        {
            "name": "Project person",
            "login": "project@example.com",
            "password": "secret-456",
            G: [Command.set([base.id, pm.id])],
        }
    )
    env["res.users"].with_context(no_reset_password=True).create(
        {
            "name": "Portal customer",
            "login": "portal.customer@example.com",
            "password": "secret-789",
            "partner_id": K["p"][1].id,
            G: [Command.set([env.ref("base.group_portal").id])],
        }
    )
    g = env["res.groups"].create({"name": "Workshop", "implied_ids": [Command.link(base.id)]})
    u.write({G: [Command.link(g.id)]})
    env["ir.rule"].create(
        {
            "name": "Own machines",
            "model_id": env["ir.model"]._get("x_machine").id,
            "domain_force": "[('create_uid', '=', user.id)]",
            "groups": [Command.link(g.id)],
        }
    )


@part
def fits_views():
    v = env.ref("base.view_partner_form")
    env["ir.ui.view"].create(
        {
            "name": "Customer code on contact",
            "model": "res.partner",
            "inherit_id": v.id,
            "arch": '<xpath expr="//field[@name=\'vat\']" position="after"><field name="x_customer_code"/><field name="x_rebate"/></xpath>',
        }
    )
    tag = "tree" if SERIES < 18 else "list"
    env["ir.ui.view"].create(
        {
            "name": "Machines",
            "model": "x_machine",
            "arch": f'<{tag}><field name="x_name"/><field name="x_hours"/></{tag}>',
        }
    )
    a = env["ir.actions.act_window"].create(
        {"name": "Machines", "res_model": "x_machine", "view_mode": f"{tag},form"}
    )
    env["ir.ui.menu"].create({"name": "Machines", "action": f"ir.actions.act_window,{a.id}"})


@part
def fits_automation():
    env["ir.filters"].create(
        {
            "name": "NL customers",
            "model_id": "res.partner",
            "domain": "[('country_id.code', '=', 'NL')]",
            "context": "{'group_by': ['city']}",
        }
    )
    m = env["ir.model"]._get("res.partner")
    if SERIES >= 17:
        ba = env["base.automation"].create(
            {
                "name": "Set reference",
                "model_id": m.id,
                "trigger": "on_create_or_write",
                "filter_domain": "[('is_company', '=', True)]",
            }
        )
        env["ir.actions.server"].create(
            {
                "name": "Set reference",
                "model_id": m.id,
                "state": "code",
                "code": "x = record.name",
                "base_automation_id": ba.id,
                "usage": "base_automation",
            }
        )
    else:
        env["base.automation"].create(
            {
                "name": "Set reference",
                "model_id": m.id,
                "trigger": "on_create_or_write",
                "filter_domain": "[('is_company', '=', True)]",
                "state": "code",
                "code": "x = record.name",
            }
        )
    env["ir.actions.server"].create(
        {
            "name": "Mark",
            "model_id": m.id,
            "state": "code",
            "code": "for r in records:\n    r.write({'comment': r.phone})",
            ("groups_id" if "groups_id" in env["ir.actions.server"]._fields else "group_ids"): [
                (6, 0, env.ref("base.group_system").ids)
            ],
        }
    )
    env["mail.template"].create(
        {
            "name": "Welcome",
            "model_id": m.id,
            "subject": "Welcome {{ object.name }}",
            "body_html": '<p>Hello <t t-out="object.name"/>, your number is <t t-out="object.phone or \'\'"/></p>',
            "email_to": "{{ object.email }}",
        }
    )
    env["ir.cron"].create(
        {
            "name": "Nightly",
            "model_id": m.id,
            "state": "code",
            "code": "model.search([], limit=1)",
            "interval_number": 1,
            "interval_type": "days",
        }
    )


@part
def web():
    env["website.page"].create(
        {
            "name": "Test page",
            "url": "/test-page",
            "type": "qweb",
            "key": "website.test_page",
            "is_published": True,
            "website_id": env["website"].search([], limit=1).id,
            "arch": '<t t-name="website.test_page"><t t-call="website.layout"><div id="wrap"><h1>Test</h1></div></t></t>',
        }
    )
    b = env["blog.blog"].create({"name": "News"})
    env["blog.post"].create(
        {"name": "Post", "blog_id": b.id, "content": "<p>Hi</p>", "is_published": True}
    )


@part
def marketing():
    l = env["mailing.list"].create({"name": "Newsletter"})
    env["mailing.contact"].create(
        {"name": "Reader", "email": "reader@example.com", "list_ids": [Command.link(l.id)]}
    )
    env["mailing.mailing"].create(
        {
            "subject": "Offer",
            "body_arch": "<p>Hi</p>",
            "body_html": "<p>Hi</p>",
            "mailing_model_id": env["ir.model"]._get("mailing.list").id,
            "contact_list_ids": [Command.link(l.id)],
        }
    )


@part
def events():
    e = env["event.event"].create(
        {
            "name": "Open day",
            "date_begin": datetime.datetime(2026, 5, 1, 9),
            "date_end": datetime.datetime(2026, 5, 1, 17),
        }
    )
    env["event.registration"].create(
        {"event_id": e.id, "name": "Visitor", "email": "b@example.com", "partner_id": K["p"][0].id}
    )


@part
def loyalty():
    env["loyalty.program"].create(
        {
            "name": "Promotion",
            "program_type": "promo_code",
            "trigger": "with_code",
            "rule_ids": [Command.create({"code": "REBATE10", "mode": "with_code"})],
            "reward_ids": [Command.create({"reward_type": "discount", "discount": 10})],
        }
    )


@part
def fleet():
    br = env["fleet.vehicle.model.brand"].create({"name": "Brand"})
    mo = env["fleet.vehicle.model"].create({"name": "Van", "brand_id": br.id})
    v = env["fleet.vehicle"].create({"model_id": mo.id, "license_plate": "AB-123-C"})
    env["fleet.vehicle.log.contract"].create({"vehicle_id": v.id, "name": "Lease 17"})
    env["maintenance.request"].create({"name": "Change the oil"})


@part
def stock_misc():
    wh = env["stock.warehouse"].search([], limit=1)
    env["stock.warehouse.orderpoint"].create(
        {
            "product_id": K["prod"][8].id,
            "product_min_qty": 5,
            "product_max_qty": 20,
            "location_id": wh.lot_stock_id.id,
        }
    )
    env["stock.quant"].with_context(inventory_mode=True).create(
        {"product_id": K["prod"][9].id, "location_id": wh.lot_stock_id.id, "inventory_quantity": 77}
    ).action_apply_inventory()


@part
def taxes():
    K["tax"] = env["account.tax"].create({"name": "VAT 9", "amount": 9, "type_tax_use": "sale"})
    K["prod"][3].taxes_id = [Command.set(K["tax"].ids)]


env.cr.commit()
print("FILLED done", len(done), done)
print("FILLED failed", failed)
