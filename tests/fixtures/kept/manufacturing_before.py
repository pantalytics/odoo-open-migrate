# Manufacturing as strip.sql leaves it: orders of Community's, and what Enterprise had beside them.
#   try_load.py quality --fixture manufacturing --then quality_checks --then shop_floor
#     --then shop_floor_cost --then plm --then plm_changes --install <the modules of Open
#     Manufacturing>,mrp_account
# Every name is invented. The checks look records up by their name (manufacturing_check.py).
import base64
import json
from datetime import datetime

from odoo.fields import Command as C

env = env(context={**env.context, "tracking_disable": True, "mail_create_nolog": True})
cr = env.cr
DAY = datetime(2025, 3, 3, 8)


def new(model, **vals):
    return env[model].create(vals)


def keep(table, columns, rows, kind="table"):
    """A kept table with these columns and rows (tuples)."""
    names = [c.split()[0] for c in columns.split(", ")]
    cr.execute(f"CREATE TABLE oom_enterprise.e_{table} ({columns})")
    for row in rows:
        values = [json.dumps(v) if isinstance(v, dict) else v for v in row]
        values += [None] * (len(names) - len(row))
        marks = ", ".join(["%s"] * len(names))
        cr.execute(f"INSERT INTO oom_enterprise.e_{table} VALUES ({marks})", values)
    cr.execute("SELECT oom_enterprise.keep(%s, %s)", (table, kind))


def many(model, name, relation, pairs):
    table = f"{model.replace('.', '_')}_{name}"
    keep(table, "a int, b int", pairs, "pairs")
    cr.execute(
        "INSERT INTO oom_enterprise.fields VALUES (%s, %s, 'many2many', %s, '', 'base', %s, 'a', 'b')",
        (model, name, relation, table),
    )


def user(login, *groups):
    ids = [env.ref(g).id for g in ("base.group_user", *groups)]
    return new(
        "res.users", name=login.title(), login=login, email=f"{login}@example.com",
        group_ids=[C.set(ids)],
    )  # fmt: skip


# -- people --------------------------------------------------------------------------------
ann = user("ann", "stock.group_stock_user", "mrp.group_mrp_user")  # used Quality and PLM
bas = user("bas", "stock.group_stock_manager", "mrp.group_mrp_manager")
cor = user("cor")  # used Quality without a right on Inventory
main = env.company
main.name = "Workshop"
other = new("res.company", name="Other")
anna = new("hr.employee", name="Anna", user_id=ann.id, hourly_cost=30, company_id=main.id)
bram = new("hr.employee", name="Bram", hourly_cost=20, pin="1234", company_id=main.id)
cato = new("hr.employee", name="Cato", hourly_cost=25, company_id=main.id)
olaf = new("hr.employee", name="Olaf", hourly_cost=25, company_id=other.id)
env.ref("base.group_user")._apply_group(env.ref("mrp.group_mrp_routings"))

# -- products ------------------------------------------------------------------------------
wood, screw, table, stool, lamp, chair, varnish = (
    new("product.product", name=name, is_storable=True, standard_price=price, tracking=tracking)
    for name, price, tracking in (
        ("Wood", 10, "none"), ("Screw", 1, "none"), ("Table", 0, "none"), ("Stool", 0, "none"),
        ("Lamp", 5, "lot"), ("Chair", 5, "none"), ("Varnish", 3, "none"),
    )
)  # fmt: skip
sofa = new("product.template", name="Sofa", is_storable=True)
fabric = new("product.attribute", name="Cloth", value_ids=[C.create({"name": n}) for n in "XY"])
sofa.attribute_line_ids = [
    C.create({"attribute_id": fabric.id, "value_ids": [C.set(fabric.value_ids.ids)]})
]
timber = new("product.category", name="Timber", property_cost_method="average")
table.categ_id = timber
bench = new("mrp.workcenter", name="Bench", costs_hour=60)
oven = new("mrp.workcenter", name="Oven", costs_hour=0)


def bom(product, steps, parts, **vals):
    record = new(
        "mrp.bom",
        product_tmpl_id=product.product_tmpl_id.id,
        operation_ids=[
            C.create({"name": n, "workcenter_id": w.id, "time_cycle_manual": m, "sequence": i})
            for i, (n, w, m) in enumerate(steps)
        ],
        bom_line_ids=[C.create({"product_id": p.id, "product_qty": q}) for p, q in parts],
        **vals,
    )
    return record


table_0 = bom(table, [("Saw", bench, 10)], [(wood, 3)], active=False)
table_1 = bom(table, [("Saw", bench, 10), ("Dry", oven, 5)], [(wood, 4), (screw, 8)])
# The next version: one screw less, varnish, another time to dry.
table_2 = bom(
    table, [("Saw", bench, 10), ("Dry", oven, 9)], [(wood, 4), (screw, 7), (varnish, 1)],
    active=False,
)  # fmt: skip
stool_1 = bom(stool, [("Glue", bench, 6)], [(wood, 1)])
stool_2 = bom(stool, [("Glue", bench, 6)], [(wood, 2)], active=False)
chair_1 = bom(chair, [], [(wood, 2)])

# -- goods and orders ----------------------------------------------------------------------
stock = env["stock.warehouse"].search([("company_id", "=", main.id)], limit=1)
for product, quantity in ((wood, 500), (screw, 500), (varnish, 50)):
    env["stock.quant"]._update_available_quantity(product, stock.lot_stock_id, quantity)
place = new("stock.location", name="Rejects", location_id=stock.lot_stock_id.id)


def order(product, quantity, name, made_by):
    mo = new("mrp.production", product_id=product.id, product_qty=quantity, bom_id=made_by.id)
    mo.name = name
    mo.action_confirm()
    mo.action_assign()
    return mo


def worked(workorder, start, end, by):
    return new(
        "mrp.workcenter.productivity",
        workorder_id=workorder.id,
        workcenter_id=workorder.workcenter_id.id,
        date_start=start,
        date_end=end,
        user_id=by.id,
        loss_id=env.ref("mrp.block_reason7").id,
        company_id=main.id,
    )


done, running, planned, dropped = (
    order(table, 2, name, table_1) for name in ("MO/DONE", "MO/RUN", "MO/PLAN", "MO/CANCEL")
)
times = {}
for n, (step, by) in enumerate(zip(done.workorder_ids, (ann, bas), strict=True)):
    times[f"done{n}"] = worked(step, DAY, DAY.replace(hour=9), by)
done.qty_producing = 2
done.move_raw_ids.picked = True
done.button_mark_done()
assert done.state == "done", done.state
dropped.action_cancel()
running.workorder_ids[0].button_start()
times["old"] = worked(running.workorder_ids[0], DAY, DAY.replace(hour=10), bas)
times["open"] = running.workorder_ids[0].time_ids.filtered(lambda t: not t.date_end)
env.flush_all()
cr.execute("UPDATE mrp_workcenter_productivity SET pan_employee_id = NULL, pan_hourly_cost = NULL")
cr.execute("UPDATE mrp_workorder SET pan_employee_costs_hour = NULL")


def receipt(name, lines, close=False):
    kind = stock.in_type_id
    picking = new(
        "stock.picking",
        picking_type_id=kind.id,
        location_id=env.ref("stock.stock_location_suppliers").id,
        location_dest_id=stock.lot_stock_id.id,
        move_ids=[
            C.create(
                {
                    "product_id": p.id,
                    "product_uom_qty": q,
                    "location_id": env.ref("stock.stock_location_suppliers").id,
                    "location_dest_id": stock.lot_stock_id.id,
                }
            )
            for p, q, _lots in lines
        ],
    )
    picking.name = name
    picking.action_confirm()
    for move, (p, q, lots) in zip(picking.move_ids, lines, strict=True):
        if lots:
            move.move_line_ids.unlink()
            for lot in lots:
                new(
                    "stock.move.line", move_id=move.id, picking_id=picking.id, product_id=p.id,
                    lot_id=new("stock.lot", name=lot, product_id=p.id).id, quantity=q / len(lots),
                )  # fmt: skip
        move.picked = close
    if close:
        picking.button_validate()
        assert picking.state == "done"
    return picking


came = receipt("IN/DONE", [(wood, 10, ()), (lamp, 4, ("L1", "L2"))], close=True)
coming = receipt("IN/OPEN", [(wood, 20, ()), (lamp, 6, ("L3", "L4")), (screw, 5, ())])
env.flush_all()

# -- Quality -------------------------------------------------------------------------------
LOG = "create_uid int, write_uid int, create_date timestamp, write_date timestamp"
log = (ann.id, bas.id, DAY, DAY)
KINDS = (
    "instructions",
    "passfail",
    "measure",
    "picture",
    "register_consumed_materials",
    "dowsing",
    "worksheet",
    "print_label",
)
keep(
    "quality_point_test_type",
    "id int, name jsonb, technical_name text, active bool",
    [(i, {"en_US": k}, k, True) for i, k in enumerate(KINDS, 1)],
)
keep(
    "mail_alias",
    "id int, alias_name text, alias_model_id int, alias_contact text",
    [(1, "quality", 1, "followers"), (2, None, 1), (3, "eco", 1, "everyone")],
    "rows",
)
keep(
    "quality_alert_team",
    f"id int, name jsonb, sequence int, color int, company_id int, alias_id int, {LOG}",
    [
        (1, {"en_US": "Inspectors", "nl_NL": "Keurders"}, 5, 3, main.id, 1, *log),
        (2, {"en_US": "Night"}, None, None, 99999, 2, *log),
    ],
)
keep(
    "quality_alert_stage",
    f"id int, name jsonb, sequence int, folded bool, done bool, {LOG}",
    [
        (11, {"en_US": "Seen"}, 2, False, False, *log),
        (10, {"en_US": "Fresh"}, 1, False, False, *log),
        (12, {"en_US": "Solved"}, 3, True, True, *log),
    ],
)
many("quality.alert.stage", "team_ids", "quality.alert.team", [(12, 1), (12, 77)])
keep("quality_reason", f"id int, name jsonb, {LOG}", [(1, {"en_US": "Wet wood"}, *log)])
keep(
    "quality_tag",
    f"id int, name jsonb, color int, {LOG}",
    [(1, {"en_US": "Rush"}, 4, *log), (2, {"en_US": "Rush"}, 5, *log), (3, {"en_US": "Big"}, 1)],
)
keep(
    "quality_point",
    "id int, name text, title text, sequence int, active bool, company_id int, team_id int, "
    "user_id int, test_type_id int, measure_on text, measure_frequency_type text, "
    "measure_frequency_value float, measure_frequency_unit_value int, measure_frequency_unit text, "
    "testing_percentage_within_lot float, norm float, norm_unit text, tolerance_min float, "
    "tolerance_max float, note jsonb, failure_message jsonb, reason text, operation_id int, "
    f"component_id int, {LOG}, worksheet_template_id int, test_report_type text",
    [
        (1, "QCP00001", "Look at it", 1, True, main.id, 1, ann.id, 2, "product", "all", 10, 1, "day",
         100, 0, "", 0, 0, {"en_US": "<p>Look</p>", "nl_NL": "<p>Kijk</p>"},
         {"en_US": "<p>Set apart</p>"}, "<p>Why</p>", None, None, *log),
        (2, "QCP00002", "Length", 2, True, main.id, 1, 99999, 3, "move_line", "random", 0, 1, "day",
         25, 10, "mm", 9.5, 10.5, None, None, None, None, None, *log),
        (3, "QCP00003", "Saw straight", 3, True, main.id, 1, None, 2, "operation", "periodical", 0,
         2, "week", 0, 0, "", 0, 0, None, None, None, table_1.operation_ids[0].id, None, *log),
        (4, "QCP00004", None, 4, False, main.id, None, None, 5, "operation", "periodical", 0, 0,
         None, 100, 0, "", 0, 0, None, None, None, table_1.operation_ids[1].id, screw.id, *log),
        (5, "QCP00017", "Odd", 5, True, main.id, 1, None, 6, "moonphase", "random", 100, 1, "day",
         200, 0, "", 5, 2, None, None, None, 99999, None, *log),
        (6, "QCP00006", "Backwards", 6, True, main.id, 1, None, 3, "product", "random", 40, 1,
         "day", 100, 0, "", 5, 2, None, None, None, None, None, *log),
        (7, "QCP00007", "Whole transfer", 7, True, main.id, 1, None, 4, "operation", "all", 0, 1,
         "day", 100, 0, "", 0, 0, None, None, None, None, None, *log),
        (8, "QCP00008", "Saw straight", 3, True, main.id, 1, None, 2, "operation", "all", 0,
         2, "week", 0, 0, "", 0, 0, None, None, None, table_2.operation_ids[0].id, None, *log),
        (9, "QCP00009", "Paint", 9, True, main.id, 1, None, 7, "product", "on_demand", 0, 1, "day",
         100, 0, "", 0, 0, None, None, None, None, None, *log, 5, "pdf"),
        (10, "QCP00010", "Label", 10, True, main.id, 1, None, 8, "product", "on_demand", 0, 1,
         "day", 100, 0, "", 0, 0, None, None, None, None, None, *log, None, "zpl"),
        (11, "QCP00011", "Empty", 11, True, main.id, 1, None, 7, "product", "on_demand", 0, 1,
         "day", 100, 0, "", 0, 0, None, None, None, None, None, *log, 6, "pdf"),
    ],
)  # fmt: skip
kind = stock.in_type_id.id
many("quality.point", "picking_type_ids", "stock.picking.type", [
    (1, kind), (2, kind), (7, kind), (9, kind), (10, kind), (11, kind),
])  # fmt: skip
many("quality.point", "product_ids", "product.product", [(1, wood.id), (2, lamp.id), (2, 99999)])
many("quality.point", "product_category_ids", "product.category", [(6, timber.id)])
many("quality.point", "failure_location_ids", "stock.location", [(1, place.id)])

lots = {lot.name: lot.id for lot in env["stock.lot"].search([("product_id", "=", lamp.id)])}
line_of = {ln.lot_id.name: ln.id for ln in (came | coming).move_line_ids if ln.lot_id}
CHECK = (
    "id int, name text, title text, point_id int, company_id int, team_id int, test_type_id int, "
    "quality_state text, user_id int, control_date timestamp, measure float, picking_id int, "
    "product_id int, move_line_id int, lot_line_id int, production_id int, workorder_id int, "
    "employee_id int, failure_location_id int, qty_tested float, qty_passed float, qty_failed float, "
    "additional_note text, is_deleted bool, component_id int, worksheet_template_id int, "
    f"note text, reason text, {LOG}"
)
saw, dry = running.workorder_ids


def check(i, point, kind, state, **more):
    at = [c.split()[0] for c in CHECK.split(", ")]
    row = {
        "id": i, "name": f"QC{i:05}", "point_id": point, "company_id": main.id, "team_id": 1,
        "test_type_id": kind, "quality_state": state, "create_uid": ann.id, "create_date": DAY,
        "write_uid": bas.id, "write_date": DAY, **more,
    }  # fmt: skip
    if state != "none":
        row = {"user_id": ann.id, "control_date": DAY} | row
    return tuple(row.get(name) for name in at)


keep(
    "quality_check",
    CHECK,
    [
        check(1, 1, 2, "pass", picking_id=came.id, product_id=wood.id, additional_note="Fine"),
        check(2, 2, 3, "fail", picking_id=came.id, product_id=lamp.id, measure=11.25,
              move_line_id=line_of["L1"], lot_line_id=lots["L1"], qty_tested=2, qty_passed=1.5,
              qty_failed=0.5, failure_location_id=place.id),
        check(3, 2, 3, "pass", picking_id=came.id, product_id=lamp.id, measure=0,
              move_line_id=line_of["L2"], lot_line_id=lots["L2"]),
        check(4, 1, 2, "none", picking_id=coming.id, product_id=wood.id, user_id=ann.id),
        check(5, 2, 3, "none", picking_id=coming.id, product_id=lamp.id,
              move_line_id=line_of["L3"], lot_line_id=lots["L3"]),
        check(6, 1, 2, "none", picking_id=coming.id, product_id=screw.id),  # not of this point now
        check(7, None, 2, "fail", picking_id=coming.id, product_id=wood.id,
              failure_location_id=place.id, title="By hand"),
        check(8, 7, 4, "pass", picking_id=coming.id, product_id=wood.id),
        check(9, 3, 2, "none", production_id=running.id, workorder_id=saw.id, product_id=table.id),
        check(10, 4, 5, "none", production_id=running.id, workorder_id=dry.id, is_deleted=True,
              component_id=screw.id),
        check(11, 3, 2, "pass", production_id=done.id, workorder_id=done.workorder_ids[0].id,
              product_id=table.id, employee_id=bram.id),
        check(12, 77, 2, "moon", production_id=dropped.id, title="Lost its point"),
        check(13, 9, 7, "pass", picking_id=came.id, product_id=wood.id, worksheet_template_id=5),
        check(14, 9, 7, "none", picking_id=coming.id, product_id=wood.id, worksheet_template_id=5),
        check(15, 10, 8, "pass", picking_id=came.id, product_id=wood.id),
        check(16, None, 2, "pass", picking_id=came.id, product_id=wood.id, title="Asked by Ann",
              note="<p>Feel it</p>", reason="<p>Soft</p>"),
    ],
)  # fmt: skip
keep(
    "quality_alert",
    "id int, name text, title text, stage_id int, company_id int, team_id int, user_id int, "
    "reason_id int, priority text, partner_id int, product_id int, product_tmpl_id int, "
    "picking_id int, check_id int, production_id int, workorder_id int, workcenter_id int, "
    "description text, action_corrective text, action_preventive text, date_assign timestamp, "
    f"date_close timestamp, email_cc text, {LOG}",
    [
        (1, "QA00001", "Too long", 11, main.id, 1, ann.id, 1, "2", main.partner_id.id, lamp.id,
         lamp.product_tmpl_id.id, came.id, 2, None, None, None, "<p>Long</p>", "<p>Cut</p>",
         "<p>Measure</p>", DAY, None, None, *log),
        (2, "QA00009", "Crooked", 12, main.id, 1, None, None, "0", None, None, sofa.id, None, 11,
         done.id, done.workorder_ids[0].id, bench.id, None, None, None, None, DAY, "x@example.com",
         *log),
        (3, None, None, 99, None, None, None, None, None, None, None, wood.product_tmpl_id.id),
    ],
)  # fmt: skip
many("quality.alert", "tag_ids", "quality.tag", [(1, 1), (1, 2), (1, 3)])
many("quality.alert", "lot_ids", "stock.lot", [(1, lots["L1"])])
