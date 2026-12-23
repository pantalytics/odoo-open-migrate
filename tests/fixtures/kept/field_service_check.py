from datetime import datetime

Order = env["fsm.order"].with_context(active_test=False)
orders = {o.pan_source_id: o for o in Order.search([])}
assert sorted(orders) == [9401, 9402, 9403, 9404], sorted(orders)  # not the office's task
noise, service, off, later = (orders[i] for i in sorted(orders))

# the job
assert noise.pan_title == "Boiler makes noise" and "cellar" in noise.description
assert noise.pan_source_model == "project.task"
assert noise.team_id.name == "On-site visits" and noise.priority == "1"
assert noise.tag_ids.mapped("name") == ["Heating"]
assert noise.create_date == datetime(2024, 5, 2, 8) and noise.create_uid.login == "robin"
numbers = [o.name for o in sorted(orders.values(), key=lambda o: o.create_date)]
assert numbers == sorted(numbers) and len(set(numbers)) == 4, numbers

# where it stands
stage = {k: o.stage_id.get_external_id()[o.stage_id.id].split(".")[1] for k, o in orders.items()}
assert stage == {
    9401: "fsm_stage_scheduled",
    9402: "fsm_stage_completed",
    9403: "fsm_stage_cancelled",
    9404: "fsm_stage_new",
}, stage

# when
assert (noise.scheduled_date_end - noise.scheduled_date_start).total_seconds() == 7200
assert noise.scheduled_duration == 2
assert service.scheduled_date_start == datetime(2024, 4, 1, 9)
assert service.scheduled_date_end == datetime(2024, 4, 1, 11)
assert service.date_end == datetime(2024, 4, 1, 10, 45)
assert not later.scheduled_date_start and later.request_late == datetime(2031, 1, 1, 11)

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
Mine = Order.with_user(robin)
assert Mine.search([]).ids == [noise.id]
assert Mine.search(Mine.pan_action_my_work_today()["domain"]).ids in ([noise.id], [])
noise.with_user(robin).pan_action_start()
assert noise.stage_id.name == "In progress"

# what was done
assert "<li>Pressure (bar): 1.5</li>" in service.resolution, service.resolution
assert "Valve &lt;new&gt;" in service.resolution and "Leak" not in service.resolution
assert service.signed_by == "Pat Porter" and service.signature
assert service.signed_on == datetime(2024, 4, 1, 10, 45)
line = env["account.analytic.line"].browse(9501)
assert line.pan_fsm_order_id == service and line.task_id.id == 9402
assert not service.pan_duration, "nothing to bill twice"

# the task is left alone
task = env["project.task"].browse(9402)
assert task.state == "1_done" and task.effective_hours == 1.5
assert task.write_date == datetime(2024, 4, 1, 10, 45), task.write_date
if "project_task_id" in Order._fields:
    assert service.project_task_id == task and task.fsm_order_ids == service
    assert service.team_id.project_id.id == 9201

assert not env["mail.mail"].search([]).filtered(lambda m: m.model == "fsm.order")
env.cr.rollback()
