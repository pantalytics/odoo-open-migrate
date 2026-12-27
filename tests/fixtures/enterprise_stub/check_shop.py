"""What must have come out of customer_all8.py (manufacturing), and the work that goes on: in
`odoo shell` on the result, as check_all.py. Every line that is not so is printed; `SHOP ok` when
all are."""

env = env(context=dict(env.context, active_test=False))
wrong = []


def check(what, is_, must=True):
    if is_ != must:
        wrong.append(f"{what}: {is_!r}, not {must!r}")


def one(model, name, field="name"):
    found = env[model].search([(field, "=", name)])
    check(f"{model} {name}", len(found), 1)
    return found[:1]


def says(record, text):
    return text in "".join(record.message_ids.mapped("body"))


faye, hugo = one("res.users", "faye", "login"), one("res.users", "hugo", "login")
done, busy, ready, stopped = (
    one("mrp.production", f"DESK/{n}") for n in ("DONE", "BUSY", "READY", "STOP")
)
check("orders", [o.state for o in done | ready | stopped], ["done", "confirmed", "cancel"])
check("the running one", busy.state, "progress")

# ---- quality
wet = one("pan.quality.point", "Dry enough", "title")
check("its measure", (wet.norm, wet.tolerance_min, wet.tolerance_max), (10, 8, 12))
check("asked", (wet.test_type, wet.measure_on, wet.frequency), ("measure", "product", "all"))
check("never Must Pass", env["pan.quality.point"].search([("must_pass", "=", True)]).ids, [])
edges = one("pan.quality.point", "Edges", "title")
check("on the operation", edges.operation_id.bom_id.code, "DESK-2")
soaked = one("pan.quality.check", "QC00001")
check("failed", (soaked.state, soaked.measure, soaked.user_id), ("fail", 14.5, faye))
check("its note", "Soaked" in soaked.additional_note and says(soaked, "Called the mill"))
check("its place", soaked.failure_location_id.name, "Rejects")
shot = one("pan.quality.check", "QC00006")
check("with a picture", bool(shot.picture) and shot.state, "pass")
sawn = one("pan.quality.check", "QC00003")
check("who did it", (sawn.employee_id.name, sawn.workorder_id), ("Nora", done.workorder_ids[0]))
wet_oak = one("pan.quality.alert", "Mill sends wet oak", "title")
check("alert", (wet_oak.check_id, wet_oak.stage_id.name), (soaked, "New"))
check("to do", wet_oak.activity_ids.mapped("summary"), ["Ring"])
mill = env["ir.attachment"].search([("name", "=", "mill.pdf")])
check("its file", (mill.res_model, mill.res_id), ("pan.quality.alert", wet_oak.id))
check("solved", one("pan.quality.alert", "Scratches", "title").is_closed)

# ---- the shop floor
times = done.workorder_ids.time_ids
check("who worked", sorted(times.mapped("pan_employee_id.name")), ["Nora", "Otis"])
check("for how much", sorted(times.mapped("pan_hourly_cost")), [19, 28])
clock = busy.workorder_ids.time_ids.filtered(lambda t: not t.date_end)
check("clocked in", clock.pan_employee_id.name, "Nora")
check("assigned", busy.workorder_ids[0].pan_assigned_employee_ids.name, "Otis")
check("the note", says(busy, "Use the blue oil"))
bench = one("mrp.workcenter", "Saw Bench")
check("operators", sorted(bench.pan_employee_ids.mapped("name")), ["Nora", "Otis"])

# ---- engineering changes
stronger, oiled, lighter = (
    env["pan.plm.change"].search([("name", "=like", f"ECO000{n}%")]) for n in (1, 2, 3)
)
check("changes", (stronger | oiled | lighter).mapped("state"), ["done", "progress", "draft"])
check("history", stronger.line_ids.mapped("new_value"), ["4 Units"])
check("approved", stronger.approval_ids.mapped("user_id"), hugo)
check("versions", [b.pan_version for b in (stronger.bom_id | oiled.bom_id | oiled.new_bom_id)],
      [1, 2, 3])  # fmt: skip
check("what changes", {(r.name, r.field_name or r.action) for r in oiled.line_ids},
      {("DESK-3: Desk (V3)", "code"), ("Bolt", "product_qty"), ("Oil", "add"),
       ("Painting", "time_cycle_manual"), ("Edges", "remove")})  # fmt: skip
check("still asked", (oiled.approval_ids.state, says(oiled, "paint shop")), ("open", True))
drawing = env["ir.attachment"].search([("name", "=", "drawing.pdf")])
check("its drawing", (drawing.res_model, drawing.res_id), ("pan.plm.change", oiled.id))

# ---- and the work goes on
env = env(context={k: v for k, v in env.context.items() if k != "active_test"})


def answer(checks, user):
    for todo in checks.filtered(lambda c: c.state == "none"):
        if todo.test_type == "measure":
            todo.with_user(user)._answer(measure=10.0)
        else:
            todo.with_user(user)._answer("pass")


awaited = one("stock.picking", "OAK/IN/2")
check("one check to do", awaited.pan_check_ids.mapped("state"), ["none"])
awaited.move_ids.write({"quantity": 7, "picked": True})
awaited.with_user(faye).button_validate()
check("not before it is done", awaited.state, "assigned")
answer(awaited.pan_check_ids, faye)
awaited.with_user(faye).button_validate()
check("received", (awaited.state, len(awaited.pan_check_ids)), ("done", 1))

for order, quantity in ((busy, 3), (ready, 1)):
    order = order.with_env(env)
    if order == ready:  # at the other one Nora is still clocked in
        order.workorder_ids[0].with_user(faye).button_start()
    answer(order.pan_check_ids, faye)
    order.with_user(faye).qty_producing = quantity
    for work in order.workorder_ids:
        work.with_user(faye).button_finish()
    order.move_raw_ids.picked = True
    order.with_user(faye).button_mark_done()
    check(f"{order.name} finished", order.state, "done")
    check("one check each", len(order.pan_check_ids), 1)
check("its clock stopped", bool(clock.date_end))
check("with a value", busy.move_finished_ids.value > 3 * (4 * 10.35 + 8 * 0.17))

lighter.with_env(env).with_user(faye).action_start()
check("started", lighter.new_bom_id.pan_version, 3)
oiled = oiled.with_env(env)
try:
    with env.cr.savepoint():
        oiled.with_user(faye).action_apply()
    check("applied without the engineer", True, False)
except Exception as error:
    check("refused", "approval" in str(error))
oiled.with_user(hugo).with_context(pan_seen=oiled.fingerprint).action_approve()
oiled.with_user(faye).action_apply()
check("applied", (oiled.state, oiled.new_bom_id.active, oiled.bom_id.active), ("done", True, False))
desk = one("product.product", "Desk")
check("used now", env["mrp.bom"]._bom_find(desk)[desk].pan_version, 3)

env.flush_all()
print("\n".join(["SHOP wrong " + w for w in wrong] or ["SHOP ok"]))
env.cr.rollback()
