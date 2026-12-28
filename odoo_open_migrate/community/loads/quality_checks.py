"""Enterprise Quality into Open Quality (`pan_quality`): the checks and the alerts.

    quality_check  pan.quality.check with its result, who, when, the measure and the picture
    quality_alert  pan.quality.alert

Nothing is judged again: a check keeps the result it had, with the limits of its control point as
they are now, for Enterprise kept none on the check. A failed one holds nothing back (Must Pass is
off), an open one is asked before its transfer or order is done, as it was.

The app makes the checks of an open transfer or order again whenever it is opened, and takes away
the open ones it does not need. One of Enterprise that it would not ask itself (the control point
changed since, or somebody made it by hand) is marked as made by hand, so that it stays.
"""

from collections import defaultdict

CHECK, ALERT = "pan.quality.check", "pan.quality.alert"
env = env(context={**env.context, "active_test": False, "tracking_disable": True})
cr = env.cr
STATES = {k: k for k in ("none", "pass", "fail")}
CLOSED = ("done", "cancel")
KINDS = {n: n for n in ("instructions", "picture", "measure", "print_label")}
KINDS |= {"passfail": "pass_fail"}
# How the tablet split a registration, what it showed, and what the result says already.
CHECKS = """id name title company_id team_id user_id control_date point_id picking_id product_id
    note additional_note reason picture measure measure_success measure_on failure_location_id
    move_line_id quality_state test_type_id test_type lot_id lot_line_id lot_name qty_tested
    qty_passed qty_failed production_id workorder_id workcenter_id employee_id component_id
    move_id finished_product_sequence next_check_id previous_check_id is_deleted
    worksheet_document norm norm_unit tolerance_min tolerance_max component_tracking
    component_remaining_qty component_uom_id qty_done finished_lot_id finished_lot_ids
    worksheet_template_id message_main_attachment_id create_uid create_date write_uid
    write_date"""
ALERTS = """id name title company_id team_id user_id stage_id reason_id priority partner_id
    product_id product_tmpl_id picking_id check_id description action_corrective
    action_preventive date_assign date_close production_id workorder_id workcenter_id lot_id
    lot_ids email_cc message_main_attachment_id create_uid create_date write_uid write_date"""
direct = Direct(kept, "Quality", """
word|{} checks had a result we do not know. They are to do here, the old result is in the export.
point|{} checks had a control point that is not there any more. They have their title only.
deleted|{} checks were a step somebody deleted on the tablet. They are passed here, with the note
 Deleted.
hand|{} open checks are not asked by a control point as it is now. They stay, as checks made by
 hand.
location|{} failed checks sent only a part of the goods to a failure location, of a transfer or
 order that is still open. The place is in the note of the check, and the goods stay where they are.
person|{} open checks named somebody. Here a check has a person when it is answered.
stage|{} quality alerts had no stage. They are in the first one.
product|{} quality alerts named a product with several variants. The product is in the description.
company|{} records of Quality had no company. They have the one of the first company here.
""")  # fmt: skip


def alive_in(rows, **names):
    """{column: the ids of it that exist now} for the columns that point to Community's records."""
    return {n: kept.alive(model, {r.get(n) for r in rows}) for n, model in names.items()}


def lots_of(model, rows):
    """{record id: names of its lots}, from the columns each version had for them."""
    linked = kept.linked(model, "lot_ids")
    found = {
        r["id"]: [*linked.get(r["id"], []), r.get("lot_line_id"), r.get("lot_id")] for r in rows
    }
    alive = kept.alive("stock.lot", {i for ids in found.values() for i in ids})
    names = {lot.id: lot.name for lot in env["stock.lot"].browse(alive)}
    return {
        i: {lot: names[lot] for lot in dict.fromkeys(ids) if lot in names}
        for i, ids in found.items()
    }


def state_of(ids, model):
    if not ids:
        return {}
    cr.execute(f'SELECT id, state FROM "{env[model]._table}" WHERE id = ANY(%s)', (list(ids),))
    return dict(cr.fetchall())


def part_of(row, state):
    """How many failed, when it was not all of it."""
    return (row.get("qty_failed") or 0) if state == "fail" and row.get("qty_passed") else 0


def note_of(row, state, deleted, extra):
    """What the person wrote, and what has no field of its own."""
    failed = part_of(row, state) if not row.get("failure_location_id") else 0
    parts = [kept.text(row.get("additional_note"))]
    parts += [f"Failed: {failed:g}"] if failed else []
    parts += ["Deleted"] if deleted else []
    return "\n".join([p for p in [*parts, *extra] if p]) or None


def check_values(row, here, points, teams, lots, is_open):
    point = points.get(ids_of_points.get(row.get("point_id")))
    direct.add("point", bool(row.get("point_id")) and not point)
    deleted = bool(row.get("is_deleted")) and row.get("quality_state") != "fail"
    state = (
        "pass" if deleted else direct.word("quality_check", row, "quality_state", STATES, "none")
    )
    direct.add("deleted", deleted)
    direct.add("person", state == "none" and bool(row.get("user_id")))
    kind = point["test_type"] if point else KINDS.get(types.get(row.get("test_type_id")))
    template = templates.get(row.get("worksheet_template_id"))
    if not point and template and types.get(row.get("test_type_id")) == "worksheet":
        kind = "worksheet"
    if kind == "worksheet":
        template = template or point["template_id"]
    name = row.get("name") or f"QC{row['id']:05}"
    product, line = here("product_id", row), here("move_line_id", row)
    limits = {n: point[n] if point else row.get(n) for n in LIMITS}
    if is_open and point:
        # As the app would make it, so that it knows this one.
        product = None if point["measure_on"] == "operation" else product
        line = line if point["measure_on"] == "line" else None
    direct.add("company", not row.get("company_id"))
    values = {
        "name": name,
        "title": kept.text(row.get("title")) or (point and point["title"]) or name,
        "point_id": point and point["id"],
        "company_id": row.get("company_id") or first_company,
        "team_id": teams.get(row.get("team_id")),
        "is_manual": not point or point["frequency"] == "on_demand",
        "picking_id": here("picking_id", row),
        "product_id": product,
        "move_line_id": line,
        "lot_name": ", ".join(lots.values()) or None,
        "test_type": kind or "instructions",
        "template_id": template if kind == "worksheet" else None,
        "test_report_type": point["test_report_type"] if point else "pdf",
        "label_made": kind == "print_label" and state == "pass",
        "own_note": None if point else kept.text(row.get("note")) or None,
        "reason": kept.text(row.get("reason")) or None,
        **limits,
        "must_pass": False,
        "state": state,
        "measure": row.get("measure") or 0,
        "has_measure": kind == "measure" and state != "none" and not deleted,
        "additional_note": note_of(row, state, deleted, []),
        "user_id": direct.user(row.get("user_id")) if state != "none" else None,
        "control_date": row.get("control_date") if state != "none" else None,
        "failure_location_id": here("failure_location_id", row) if state == "fail" else None,
        "failed_qty": part_of(row, state) if here("failure_location_id", row) else 0,
        "good_qty": (row.get("qty_passed") or 0) if state == "fail" else 0,
        **direct.log(row),
    }
    if with_orders:
        step = point and point.get("operation_id")
        values["production_id"] = here("production_id", row)
        # A check of the order as a whole belongs to no work order here.
        order_only = is_open and point and not step
        values["workorder_id"] = None if order_only else here("workorder_id", row)
        values["workcenter_id"] = centers.get(values["workorder_id"])
        values["move_line_id"] = None if is_open and values["production_id"] else line
    if with_operators:
        values["employee_id"] = here("employee_id", row) if state != "none" else None
    return values


def load_checks(teams):
    rows = kept.rows("quality_check")
    names = {
        "picking_id": "stock.picking", "product_id": "product.product",
        "move_line_id": "stock.move.line", "failure_location_id": "stock.location",
    }  # fmt: skip
    if with_orders:
        names |= {"production_id": "mrp.production", "workorder_id": "mrp.workorder"}
    names |= {"employee_id": "hr.employee"} if with_operators else {}
    alive = alive_in(rows, **names)
    pickings = state_of(alive["picking_id"], "stock.picking")
    orders = state_of(alive.get("production_id"), "mrp.production")
    if with_orders:
        cr.execute("SELECT id, workcenter_id FROM mrp_workorder")
        centers.update(cr.fetchall())
    cr.execute("SELECT * FROM pan_quality_point")
    columns = [c.name for c in cr.description]
    points = {r[columns.index("id")]: dict(zip(columns, r, strict=True)) for r in cr.fetchall()}
    for point in points.values():
        point["title"] = kept.text(point["title"])
    lots, vals = lots_of("quality.check", rows), []

    def here(name, row):
        return row.get(name) if row.get(name) in alive[name] else None

    still_open = []
    for row in rows:
        state = orders.get(row.get("production_id")) or pickings.get(row.get("picking_id"))
        is_open = state is not None and state not in CLOSED
        still_open.append(is_open)
        vals.append(check_values(row, here, points, teams, lots[row["id"]], is_open))
    new = direct.insert("pan_quality_check", vals)
    ids = dict(zip((r["id"] for r in rows), new, strict=True))
    keep_worksheets(ids)
    kept.chatter("quality.check", CHECK, ids)
    kept.carried("quality_check", [i for i in ids if ("quality_check", i) not in direct.odd])
    on_open(env[CHECK].browse([i for i, is_open in zip(new, still_open, strict=True) if is_open]))
    return ids


def keep_worksheets(ids):
    """The file of a step was in a field: here it is one of the record's files."""
    cr.execute(
        "UPDATE ir_attachment a SET res_model = %s, res_field = NULL, res_id = t.new "
        "FROM unnest(%s::int[], %s::int[]) AS t(old, new) WHERE a.res_model = 'oom:quality.check' "
        "AND a.res_field = 'worksheet_document' AND a.res_id = t.old",
        (CHECK, list(ids), list(ids.values())),
    )


def on_open(checks):
    """What only matters while the transfer or order goes on."""
    for check in checks.filtered("failure_location_id"):
        place = check.failure_location_id
        if check._lines().location_dest_id != place:
            # The app would send all of it there when the document is done.
            some = f"Failed: {check.failed_qty:g}" if check.failed_qty else None
            note = "\n".join(filter(None, [check.additional_note, some, place.complete_name]))
            check.write({"failure_location_id": False, "failed_qty": 0, "additional_note": note})
            direct.add("location")
    documents = defaultdict(set)
    for check in checks:
        documents[check._document()].add(check.id)
    for document in documents:
        all_here = document.pan_check_ids
        needed = env[CHECK]
        # As the app will ask it: without the control points that are archived.
        asked = document.with_context(active_test=True)._pan_plan()
        for point, product, line, lot, extra in asked:
            needed |= document._pan_find_check(all_here, point, product, line, lot, extra)
        other = (all_here - needed).filtered(lambda c: c.state == "none" and not c.is_manual)
        other = other.filtered(lambda c, d=document: not d._pan_keeps(c))
        direct.add("hand", len(other))
        other.write({"is_manual": True})
    env.flush_all()


def load_alerts(teams, checks):
    rows = kept.rows("quality_alert")
    names = {
        "partner_id": "res.partner", "product_id": "product.product",
        "product_tmpl_id": "product.template", "picking_id": "stock.picking",
    }  # fmt: skip
    orders = {
        "production_id": "mrp.production", "workorder_id": "mrp.workorder",
        "workcenter_id": "mrp.workcenter",
    }  # fmt: skip
    names |= orders if with_orders else {}
    alive = alive_in(rows, **names)
    stages, reasons = direct.map("quality.alert.stage"), direct.map("quality.reason")
    tags, lots = direct.map("quality.tag"), lots_of("quality.alert", rows)
    first = env["pan.quality.alert.stage"].search([], limit=1)
    done = {s.id: s.done for s in env["pan.quality.alert.stage"].search([])}
    vals = []
    for row in rows:
        here = {n: row.get(n) if row.get(n) in alive[n] else None for n in names}
        about = kept.text(row.get("description")) or ""
        template = env["product.template"].browse(here.pop("product_tmpl_id") or [])
        if template and not here["product_id"]:
            if len(template.product_variant_ids) == 1:
                here["product_id"] = template.product_variant_ids.id
            else:
                about += str(Markup("<p>%s</p>") % template.name)
                direct.add("product")
        direct.add("stage", row.get("stage_id") not in stages)
        direct.add("company", not row.get("company_id"))
        stage = stages.get(row.get("stage_id"), first.id)
        name = row.get("name") or f"QA{row['id']:05}"
        vals.append(
            {
                "name": name,
                "title": kept.text(row.get("title")) or name,
                "stage_id": stage,
                "is_closed": done[stage],
                "company_id": row.get("company_id") or first_company,
                "team_id": teams.get(row.get("team_id")),
                "user_id": direct.user(row.get("user_id")),
                "priority": row.get("priority") or "0",
                "color": row.get("color") or 0,
                "reason_id": reasons.get(row.get("reason_id")),
                **here,
                "lot_name": ", ".join(lots[row["id"]].values()) or None,
                "email_cc": row.get("email_cc") or None,
                "check_id": checks.get(row.get("check_id")),
                "description": about or None,
                "corrective_action": kept.text(row.get("action_corrective")) or None,
                "preventive_action": kept.text(row.get("action_preventive")) or None,
                "date_assign": row.get("date_assign"),
                "date_close": row.get("date_close"),
                **direct.log(row),
            }
        )
    ids = dict(zip((r["id"] for r in rows), direct.insert("pan_quality_alert", vals), strict=True))
    kept.chatter("quality.alert", ALERT, ids)
    linked = kept.linked("quality.alert", "tag_ids")
    pairs = {(ids.get(a), tags.get(t)) for a, found in linked.items() for t in found}
    direct.link(ALERT, "tag_ids", {p for p in pairs if all(p)})
    direct.link(ALERT, "lot_ids", {(ids[a], lot) for a, found in lots.items() for lot in found})
    kept.carried("quality_alert", ids)


LIMITS = ("norm", "norm_unit", "tolerance_min", "tolerance_max")
if kept.has("quality_check") and direct.once("quality.checks"):
    from markupsafe import Markup

    with_orders = "production_id" in env[CHECK]._fields
    with_operators = "employee_id" in env[CHECK]._fields
    types = {r["id"]: r.get("technical_name") for r in kept.rows("quality_point_test_type")}
    templates = direct.map("worksheet.template")
    ids_of_points, centers = direct.map("quality.point"), {}
    first_company = env["res.company"].search([], limit=1).id
    teams = direct.map("quality.alert.team")
    load_alerts(teams, load_checks(teams))
    direct.count_on("pan.quality.check", "pan_quality_check")
    direct.count_on("pan.quality.alert", "pan_quality_alert")
    kept.unplaced("quality_check", CHECKS.split(), "Quality: a check")
    kept.unplaced("quality_alert", ALERTS.split(), "Quality: an alert")
    env.invalidate_all()
    direct.say()
