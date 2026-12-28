# After settle.py: the work goes on in the open apps, as the people who did it before.
import csv
import io
import zipfile


def named(model, name, field="name"):
    return env[model].search([(field, "=", name)])


with zipfile.ZipFile("/var/lib/odoo/oom_left_behind.zip") as zf:

    def left(table):
        return list(csv.DictReader(io.StringIO(zf.read(f"data/{table}.csv").decode("utf-8-sig"))))

    assert {r["id"]: r["in the new Odoo"] for r in left("quality_check")}["12"] == "no"
    assert [r["name"] for r in left("mrp_eco") if r["in the new Odoo"] == "no"] == [
        "ECO0006: Lost", "ECO0007: No type",
    ]  # fmt: skip

ann, bas = named("res.users", "ann", "login"), named("res.users", "bas", "login")
running, planned = named("mrp.production", "MO/RUN"), named("mrp.production", "MO/PLAN")
came, coming = named("stock.picking", "IN/DONE"), named("stock.picking", "IN/OPEN")
wood = named("product.product", "Wood")
Check = env["pan.quality.check"]


def do(checks, user, **how):
    """Answer the open ones as the dialog does."""
    for check in checks.filtered(lambda c: c.state == "none"):
        check.with_user(user)._answer("pass", *how.get(check.test_type, ()))


# A transfer: what was done stays, what was open is asked, once.
before = coming.pan_check_ids
coming._pan_sync_checks()
assert coming.pan_check_ids == before, (coming.pan_check_ids - before).mapped("title")
coming.move_ids.picked = True
assert coming.with_user(ann).button_validate()["res_model"] == "pan.quality.check.wizard"
do(before, ann, measure=(10.0,))
assert all(c.user_id for c in before) and before.filtered("measure").measure == 10
coming.with_user(ann).button_validate()
assert coming.state == "done" and before.mapped("state").count("fail") == 1  # and that held nothing
assert coming.move_line_ids.location_dest_id == coming.location_dest_id

# An order that was running: its clock stops, its step is done, it is finished and valued.
steps = running.workorder_ids
todo = running.pan_check_ids.filtered(lambda c: c.state == "none")
clock = steps.time_ids.filtered(lambda t: not t.date_end)
assert todo.title == "Saw straight" and clock.pan_employee_id.name == "Anna"
do(todo, ann)
running.with_user(ann).qty_producing = 2
for step in steps:
    step.with_user(ann).button_finish()
assert clock.date_end and set(steps.mapped("state")) == {"done"}
running.move_raw_ids.picked = True
running.with_user(ann).button_mark_done()
assert running.state == "done"
old = steps.time_ids.filtered(lambda t: t.pan_employee_id.name == "Bram")
assert old.pan_hourly_cost == 20  # what Bram costs now
# The parts 96, the bench 120 and Bram 30 (half of one hour was on another order), Cato's ten
# minutes 4.17, and what Anna was clocked in here: the bench 60 and Anna 30 an hour.
worth = 250.17 + clock.duration * (60 + 30) / 60
assert abs(running.move_finished_ids.value - worth) < 0.06, (running.move_finished_ids.value, worth)
# One that was planned: from the start.
planned.button_plan()
planned.workorder_ids[0].with_user(ann).button_start()
planned.with_user(ann).action_pan_quality_checks()  # asked here, as Enterprise did at Confirm
assert planned.pan_check_ids.title == "Saw straight"
do(planned.pan_check_ids, ann)
planned.qty_producing = 2
planned.move_raw_ids.picked = True
planned.with_user(ann).button_mark_done()
assert planned.state == "done"
assert not Check.search([("production_id", "in", (running | planned).ids), ("state", "=", "none")])

# An engineering change that was open: approve, apply, and the next order is made with it.
change = env["pan.plm.change"].search([("name", "=", "ECO0002: Varnish")])
try:
    with env.cr.savepoint():
        change.with_user(ann).action_apply()
    raise AssertionError("applied without the approval of the engineer")
except Exception as error:
    assert "approval" in str(error), error
change.with_user(bas).with_context(pan_seen=change.fingerprint).action_approve()
assert not change.activity_ids.filtered(lambda a: a.user_id == bas)
change.with_user(ann).action_apply()
assert change.state == "done" and change.stage_id.name == "In use"
assert change.new_bom_id.active and not change.bom_id.active and change.new_bom_id.pan_version == 3
table = change.product_tmpl_id
assert env["mrp.bom"]._bom_find(table.product_variant_id)[table.product_variant_id].pan_version == 3
files = {d.name: d.raw for d in change.new_bom_id._pan_documents()}
assert files == {"plan.txt": b"two, larger", "paint.txt": b"blue", "new.txt": b"new"}, files
assert {d.name: d.raw for d in change.bom_id._pan_documents()} == {
    "plan.txt": b"one", "paint.txt": b"blue",
}  # fmt: skip
assert len(change.line_ids) == 6

idea = env["pan.plm.change"].search([("name", "=", "ECO0003: Idea")])
idea.with_user(ann).action_start()
assert idea.new_bom_id.pan_version == 2 and not idea.line_ids and not idea.has_conflict

# New ones go on numbering.
point = named("pan.quality.point", "Look at it", "title")
assert point.copy().name == "QCP00018"
alert = env["pan.quality.alert"].with_user(ann).create({"title": "New"})
assert alert.name == "QA00010" and alert.stage_id.name == "Fresh"
