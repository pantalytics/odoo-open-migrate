from datetime import datetime

Order = env["fsm.order"].with_context(active_test=False)
users = {u.login: u for u in env["res.users"].browse([9101, 9102, 9103, 9104])}

# who had Field Service has it here, and nobody got more than that
assert users["kim"].has_group("fieldservice.group_fsm_manager")
for login in ("sam", "lou"):
    assert users[login].has_group("fieldservice.group_fsm_user"), login
    assert not users[login].has_group("fieldservice.group_fsm_dispatcher"), login
assert not users["robin"].has_group("fieldservice.group_fsm_user_own")

# and reads no journal item that is not of a work order
journal = env["account.journal"].create({"name": "Pay", "code": "PAY", "type": "general"})
account = env["account.account"].create(
    {"name": "Wages", "code": "940000", "account_type": "expense"}
)
wages = env["account.move"].create({
    "journal_id": journal.id,
    "line_ids": [(0, 0, {"name": "Salary", "account_id": account.id, side: 10})
                 for side in ("debit", "credit")],
}).line_ids  # fmt: skip
assert len(wages) == 2
for login in ("sam", "kim"):
    assert not env["account.move.line"].with_user(users[login]).search([("id", "in", wages.ids)])


def jobs():
    orders = {o.pan_source_id: o for o in Order.search([])}
    assert sorted(orders) == [9401, 9402, 9403, 9404, 9406, 9407, 9408], sorted(
        orders
    )  # not the office's task
    noise, service, off, later, roof, _forgotten, _old = (orders[i] for i in sorted(orders))

    # the job
    assert noise.pan_title == "Boiler makes noise" and "cellar" in noise.description
    assert noise.pan_source_model == "project.task"
    assert noise.team_id.name == "On-site visits" and noise.priority == "1"
    assert noise.tag_ids.mapped("name") == ["Heating"]
    assert noise.create_date == datetime(2024, 5, 2, 8) and noise.create_uid.login == "robin"
    numbers = [o.name for o in sorted(orders.values(), key=lambda o: o.create_date)]
    assert numbers == sorted(numbers) and len(set(numbers)) == 7, numbers

    # where it stands
    stage = {
        k: o.stage_id.get_external_id()[o.stage_id.id].split(".")[1] for k, o in orders.items()
    }
    assert stage == {
        9401: "fsm_stage_scheduled",
        9402: "fsm_stage_completed",
        9403: "fsm_stage_cancelled",
        9404: "fsm_stage_new",
        9406: "fsm_stage_new",
        9407: "fsm_stage_cancelled",  # archived, never finished
        9408: "fsm_stage_completed",
    }, stage

    # the series goes on after the last visit, and makes nothing that was there
    repeat = env["pan.fsm.repeat"].search([])
    assert len(repeat) == 1 and repeat.order_ids == noise + service, repeat
    assert (repeat.repeat_interval, repeat.repeat_unit, repeat.repeat_type) == (2, "week", "until")
    assert repeat.start_at == noise.scheduled_date_start and repeat.made == 2
    env.cr.execute("SAVEPOINT next_visits")
    made = repeat._pan_make()
    first = min(made.mapped("scheduled_date_start"))
    assert (first.date() - noise.scheduled_date_start.date()).days == 14, first
    env.cr.execute("ROLLBACK TO SAVEPOINT next_visits")
    env.invalidate_all()

    # when
    assert (noise.scheduled_date_end - noise.scheduled_date_start).total_seconds() == 7200
    assert noise.scheduled_duration == 2
    assert service.scheduled_date_start == datetime(2024, 4, 1, 9)
    assert service.scheduled_date_end == datetime(2024, 4, 1, 11)
    assert service.date_end == datetime(2024, 4, 1, 10, 45)
    assert not later.scheduled_date_start and later.request_late == datetime(2031, 1, 1, 11)

    assert roof.scheduled_date_end == datetime(2031, 3, 7, 16)  # with a day off in it
    assert not any(env["res.company"].search([]).mapped("fsm_order_allow_schedule_on_leave"))

    # the other company
    assert roof.company_id.id == roof.team_id.company_id.id == 9002, roof.team_id.company_id
    assert roof.team_id != noise.team_id and roof.location_id.partner_id.id == 9120

    # where: the contact itself, which stays what it was
    assert noise.location_id.partner_id.id == 9111 and noise.location_id.city == "Lakeside"
    assert noise.pan_customer_id.id == 9110 and noise.location_id.partner_id.type == "delivery"
    assert service.location_id == later.location_id
    assert service.location_id.partner_id.type == "contact"
    assert off.location_id.partner_id == env.company.partner_id

    # who, and that they find it
    assert noise.person_id.partner_id.id == 9101 and len(noise.person_ids) == 2
    robin = env["res.users"].browse(9101)
    assert robin.has_group("pan_field_service.group_technician")
    assert not users["sam"].has_group("pan_field_service.group_technician"), "is User already"
    assert robin.action_id.id == env.ref("pan_field_service.action_my_work_today_window").id
    Mine = Order.with_user(robin)
    assert Mine.search([]).ids == [noise.id], Mine.search([])
    assert Mine.search([("pan_my_work_today", "=", True)]).ids in ([noise.id], [])
    env["hr.employee"].create({"name": "Robin Fitter", "user_id": 9101})  # hours need one
    noise.with_user(robin).pan_action_start()
    assert noise.stage_id.name == "In progress"

    # what was done
    assert service.signed_by == "Pat Porter" and service.signature
    assert service.signed_on == datetime(2024, 4, 1, 10, 45)
    line = env["account.analytic.line"].browse(9501)
    assert line.pan_fsm_order_id == service and line.task_id.id == 9402
    assert not service.pan_duration, "nothing to bill twice"
    assert not service.pan_to_invoice, "and Create invoice is not offered"
    assert not line.pan_from_clock

    # the task is left alone
    task = env["project.task"].browse(9402)
    assert task.state == "1_done" and task.effective_hours == 1.5
    assert task.write_date == datetime(2024, 4, 1, 10, 45), task.write_date
    if "project_task_id" in Order._fields:
        assert service.project_task_id == task and task.fsm_order_ids == service
        assert service.team_id.project_id.id == 9201


if "project.project" in env:
    jobs()
else:
    assert not Order.search([])

assert not env["mail.mail"].search([]).filtered(lambda m: m.model == "fsm.order")
env.cr.rollback()
