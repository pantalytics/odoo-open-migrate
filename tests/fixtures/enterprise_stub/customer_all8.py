# ---- manufacturing: orders in every state on the shop floor, quality and engineering changes
def maker(login, *groups):
    ids = [(6, 0, [env.ref(g).id for g in ("base.group_user", *groups)])]
    return new(
        "res.users", name=login.title(), login=login, email=f"{login}@example.com", **{GROUPS: ids}
    )


faye = maker("faye", "quality.group_quality_user", "mrp_plm.group_plm_user")
hugo = maker("hugo", "quality.group_quality_manager", "mrp_plm.group_plm_manager")
nora = new("hr.employee", name="Nora", user_id=faye.id, hourly_cost=30, company_id=company.id)
otis = new("hr.employee", name="Otis", hourly_cost=20, company_id=company.id)
made = {"is_storable": True} if V >= 18 else {"type": "product"}
costed = new("product.category", name="Made here", property_cost_method="average")
oak, bolt, desk, oil = (
    new("product.product", name=name, standard_price=price, categ_id=costed.id, **made)
    for name, price in (("Oak", 10.35), ("Bolt", 0.17), ("Desk", 0), ("Oil", 3))
)
ware = env["stock.warehouse"].search([("company_id", "=", company.id)], limit=1)
for part, quantity in ((oak, 200), (bolt, 900), (oil, 20)):
    counted = {"product_id": part.id, "location_id": ware.lot_stock_id.id}
    counted["inventory_quantity"] = quantity
    env["stock.quant"].with_context(inventory_mode=True).create(counted).action_apply_inventory()
saw_bench = new("mrp.workcenter", name="Saw Bench", costs_hour=60, employee_costs_hour=35)
paint_box = new("mrp.workcenter", name="Paint Box", costs_hour=12)
saw_bench.employee_ids = nora | otis


def recipe(number, parts, minutes, before=None, active=True):
    steps = (("Sawing", saw_bench, 10), ("Painting", paint_box, minutes))
    return new(
        "mrp.bom",
        product_tmpl_id=desk.product_tmpl_id.id,
        code=f"DESK-{number}",
        version=number,
        previous_bom_id=before and before.id,
        active=active,
        bom_line_ids=[(0, 0, {"product_id": p.id, "product_qty": q}) for p, q in parts],
        operation_ids=[
            (0, 0, {"name": n, "workcenter_id": w.id, "time_cycle_manual": m}) for n, w, m in steps
        ],
    )


desk_1 = recipe(1, ((oak, 3), (bolt, 8)), 5, active=False)
desk_2 = recipe(2, ((oak, 4), (bolt, 8)), 5, desk_1)
desk_3 = recipe(3, ((oak, 4), (bolt, 6), (oil, 1)), 9, desk_2, active=False)

Kind = env["quality.point.test_type"]
kinds = {k.technical_name: k.id for k in Kind.search([])}
inspectors = new("quality.alert.team", name="Inspectors")
model_id = env["ir.model"]._get("quality.alert").id
inspectors.alias_id = new("mail.alias", alias_name="inspect", alias_model_id=model_id)
fresh, solved = env.ref("quality.stage_1"), env.ref("quality.stage_3")
rejects = new("stock.location", name="Rejects", location_id=ware.lot_stock_id.id)
arrival = new(
    "quality.point",
    name="QCP00001",
    title="Dry enough",
    team_id=inspectors.id,
    test_type_id=kinds["measure"],
    measure_on="product",
    measure_frequency_type="all",
    norm=10,
    tolerance_min=8,
    tolerance_max=12,
    norm_unit="%",
    note="<p>Three places</p>",
    failure_message="<p>Back to the supplier</p>",
    picking_type_ids=[(6, 0, ware.in_type_id.ids)],
    product_ids=[(6, 0, oak.ids)],
    failure_location_ids=[(6, 0, rejects.ids)],
)
step = new(
    "quality.point",
    name="QCP00002",
    title="Edges",
    team_id=inspectors.id,
    test_type_id=kinds["passfail"],
    measure_on="operation",
    measure_frequency_type="all",
    operation_id=desk_2.operation_ids[0].id,
    picking_type_ids=[(6, 0, ware.manu_type_id.ids)],
)


def make_desks(name, quantity):
    order = new("mrp.production", product_id=desk.id, product_qty=quantity, bom_id=desk_2.id)
    order.name = name
    order.action_confirm()
    order.action_assign()
    order.button_plan()
    return order


def clock(workorder, employee, start, hours, cost):
    return new(
        "mrp.workcenter.productivity",
        workorder_id=workorder.id,
        workcenter_id=workorder.workcenter_id.id,
        employee_id=employee.id,
        employee_cost=cost,
        user_id=faye.id,
        date_start=start,
        date_end=hours and start + timedelta(hours=hours),
        loss_id=env.ref("mrp.block_reason7").id,
        company_id=company.id,
    )


early = datetime.combine(today, datetime.min.time()) - timedelta(days=3)
finished, busy, ready, stopped = (
    make_desks(f"DESK/{n}", q) for n, q in (("DONE", 2), ("BUSY", 3), ("READY", 1), ("STOP", 1))
)
clock(finished.workorder_ids[0], nora, early, 1.5, 28)
clock(finished.workorder_ids[1], otis, early + timedelta(hours=2), 0.5, 19)
finished.workorder_ids[0].employee_costs_hour = 28
finished.qty_producing = 2
for move in finished.move_raw_ids:
    if V >= 17:
        move.quantity = move.product_uom_qty
        move.picked = True
    else:
        move.quantity_done = move.product_uom_qty
finished.button_mark_done()
assert finished.state == "done", finished.state
stopped.action_cancel()
clock(busy.workorder_ids[0], otis, early, 2, 20)
busy.workorder_ids[0].button_start()
running_clock = busy.workorder_ids[0].time_ids.filtered(lambda t: not t.date_end)
running_clock.write({"employee_id": nora.id, "employee_cost": 30})
busy.workorder_ids[0].employee_assigned_ids = otis
busy.log_note = "Use the blue oil"

supplier_place = env.ref("stock.stock_location_suppliers").id


def arrive(name, quantity):
    line = {
        "product_id": oak.id,
        "product_uom_qty": quantity,
        "location_id": supplier_place,
        "location_dest_id": ware.lot_stock_id.id,
    }
    if V < 19:
        line["name"] = "Oak"
    came = new(
        "stock.picking",
        picking_type_id=ware.in_type_id.id,
        location_id=supplier_place,
        location_dest_id=ware.lot_stock_id.id,
        **{"move_ids": [(0, 0, line)]},
    )
    came.name = name
    came.action_confirm()
    return came


arrived, awaited = arrive("OAK/IN/1", 5), arrive("OAK/IN/2", 7)
if V >= 17:
    arrived.move_ids.write({"quantity": 5, "picked": True})
else:
    arrived.move_ids.quantity_done = 5
arrived._action_done()
wet = {"point_id": arrival.id, "team_id": inspectors.id, "test_type_id": kinds["measure"]}
wet |= {"measure_on": "product", "product_id": oak.id}
said = {"user_id": faye.id, "control_date": early}
soaked = new(
    "quality.check",
    name="QC00001",
    picking_id=arrived.id,
    quality_state="fail",
    measure=14.5,
    additional_note="Soaked",
    qty_tested=5,
    qty_failed=5,
    failure_location_id=rejects.id,
    **wet,
    **said,
)
soaked.message_post(body="Called the mill")
unseen = new("quality.check", name="QC00002", picking_id=awaited.id, **wet)
edges = {"point_id": step.id, "team_id": inspectors.id, "test_type_id": kinds["passfail"]}
for number, order, state in ((3, finished, "pass"), (4, busy, "none"), (5, ready, "none")):
    new(
        "quality.check",
        name=f"QC{number:05}",
        production_id=order.id,
        workorder_id=order.workorder_ids[0].id,
        employee_id=nora.id if state == "pass" else False,
        quality_state=state,
        **edges,
        **(said if state == "pass" else {}),
    )
shot = new(
    "quality.check",
    name="QC00006",
    title="Load on the truck",
    team_id=inspectors.id,
    picking_id=arrived.id,
    test_type_id=kinds["picture"],
    quality_state="pass",
    picture="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
    **said,
)
moist = new("quality.reason", name="Moisture")
for number, title, stage in ((1, "Mill sends wet oak", fresh), (2, "Scratches", solved)):
    alert = new(
        "quality.alert",
        name=f"QA{number:05}",
        title=title,
        stage_id=stage.id,
        team_id=inspectors.id,
        user_id=hugo.id,
        reason_id=moist.id,
        priority="2",
        product_id=oak.id,
        product_tmpl_id=oak.product_tmpl_id.id,
        picking_id=arrived.id,
        check_id=soaked.id if number == 1 else False,
        date_close=early if stage == solved else False,
        action_corrective="<p>Dry it</p>",
        tag_ids=[(0, 0, {"name": f"Tag {number}"})],
    )
    if number == 1:
        alert.activity_schedule("mail.mail_activity_data_todo", summary="Ring", user_id=hugo.id)
        file("mill.pdf", pdf("The mill"), alert)

better = env.ref("mrp_plm.ecotype_new_product")
idea, effective = env.ref("mrp_plm.ecostage_new"), env.ref("mrp_plm.ecostage_effective")
review = new("mrp.eco.stage", name="Review", sequence=2, type_ids=better, allow_apply_change=True)
engineer = new(
    "mrp.eco.approval.template",
    name="Engineer",
    stage_id=review.id,
    approval_type="mandatory",
    user_ids=hugo,
)


def eco(number, title, stage, state, old, now, **more):
    return new(
        "mrp.eco",
        name=f"ECO{number:04}: {title}",
        type_id=better.id,
        stage_id=stage.id,
        user_id=faye.id,
        product_tmpl_id=desk.product_tmpl_id.id,
        bom_id=old.id,
        new_bom_id=now and now.id,
        state=state,
        **more,
    )


stronger = eco(1, "Stronger", effective, "done", desk_1, desk_2, effectivity_date=early)
oiled = eco(2, "Oiled", review, "progress", desk_2, desk_3, note="<p>For outside</p>")
lighter = eco(3, "Lighter", idea, "confirmed", desk_2, None)
approved = {"status": "approved", "is_closed": True, "user_id": hugo.id, "approval_date": early}
asked = {"approval_template_id": engineer.id}
new("mrp.eco.approval", eco_id=stronger.id, **asked, **approved)
new("mrp.eco.approval", eco_id=oiled.id, status="none", **asked)
unit = {"old_uom_id": oak.uom_id.id, "new_uom_id": oak.uom_id.id}
more_oak = {"change_type": "update", "product_id": oak.id, "old_product_qty": 3}
new("mrp.eco.bom.change", eco_id=stronger.id, new_product_qty=4, **more_oak, **unit)
oiled.message_post(body="Asked the paint shop")
file("drawing.pdf", pdf("Desk"), oiled)
env.cr.commit()
print("CUSTOMER all ok")
