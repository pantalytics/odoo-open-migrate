# What maintenance_before.py has to look like in Open Manufacturing.
def named(model, name):
    return env[model].search([("name", "=", name)])


saw, oven = named("mrp.workcenter", "Saw"), named("mrp.workcenter", "Oven")
sharpen, clean, idea, undated, plain = (
    named("maintenance.request", n) for n in ("Sharpen", "Clean", "Idea", "Undated", "Plain")
)
assert named("maintenance.equipment", "Blade").pan_workcenter_id == saw
assert not named("maintenance.equipment", "Light").pan_workcenter_id
assert env["maintenance.stage"].search([("pan_confirmed", "=", True)]).mapped("name") == ["Busy"]
assert sharpen.pan_workcenter_id == saw and plain.pan_workcenter_id == oven
assert (sharpen | clean | idea | undated).mapped("pan_block_workcenter") == [True] * 4
assert not plain.pan_block_workcenter and not plain.pan_leave_id

# The time off that was there, one that was missing, and none for what does not block yet.
leaves = env["resource.calendar.leaves"].search(
    [("resource_id", "in", (saw | oven).resource_id.ids)]
)
assert len(leaves) == 2 and sharpen.pan_leave_id | clean.pan_leave_id == leaves
assert clean.pan_leave_id.date_from == clean.schedule_date
assert not idea.pan_leave_id and not undated.pan_leave_id and not undated.schedule_date

text = "\n".join(said)
for words in ("1 maintenance requests or pieces of equipment", "1 maintenance requests block their "
              "work center and had no", "1 maintenance requests block their work center without"):  # fmt: skip
    assert words in text, (words, text)

# The work goes on: when it is done the work center is free again, and nothing moved.
planned = sharpen.schedule_date
sharpen.stage_id = env["maintenance.stage"].search([("done", "=", True)], limit=1)
assert not sharpen.pan_leave_id and not leaves.exists() - clean.pan_leave_id
assert sharpen.schedule_date == planned
cr = env.cr
cr.rollback()
