"""Enterprise's maintenance of work centers into Open Manufacturing (`pan_mrp_maintenance`).

    maintenance.equipment  the work center where it stands
    maintenance.request    its work center, manufacturing order and work order, and whether it
                           blocks the work center
    maintenance.stage      Request Confirmed: from there on a request blocks
    resource.calendar.leaves  the time off of the work center stays the one it was, and goes when
                           its request is done

It goes in with SQL: writing a request through Odoo would plan it again. What was planned stays when
it was planned.
"""

env = env(context={**env.context, "active_test": False, "tracking_disable": True}, su=True)
cr = env.cr
EQUIPMENT, REQUEST, STAGE = "maintenance.equipment", "maintenance.request", "maintenance.stage"
LEAVES = "resource_calendar_leaves"
direct = Direct(kept, "Maintenance", """
gone|{} maintenance requests or pieces of equipment were of a work center that is not there any
 more.
leave|{} maintenance requests block their work center and had no time off there. They have it now,
 at the time they are planned.
when|{} maintenance requests block their work center without a planned time. Plan them.
stage|The backup does not say in which stages a request is confirmed. Set Request Confirmed on the
 stages: a request blocks its work center from there on.
""")  # fmt: skip


def fill(model, field, column, there):
    """`column` of the backup on `field`, of the records that are there."""
    table = model.replace(".", "_")
    if column not in kept.columns(table):
        return
    rows = {r["id"]: r[column] for r in kept.rows(table) if r[column]}
    alive = kept.alive(there, set(rows.values()))
    direct.add("gone", there == "mrp.workcenter" and len(set(rows) - {
        i for i, to in rows.items() if to in alive
    }))  # fmt: skip
    pairs = {i: to for i, to in rows.items() if to in alive}
    cr.execute(
        f"UPDATE {table} SET {field} = t.new FROM unnest(%s::int[], %s::int[]) AS t(id, new) "
        f"WHERE {table}.id = t.id",
        (list(pairs), list(pairs.values())),
    )


def confirmed():
    """The column of Request Confirmed, as the backup names it."""
    cr.execute(
        f"SELECT name FROM {kept.SCHEMA}.fields "
        "WHERE model = %s AND ttype = 'boolean' AND label = 'Request Confirmed'",
        (STAGE,),
    )
    found = [n for (n,) in cr.fetchall() if n in kept.columns("maintenance_stage")]
    return found[0] if len(found) == 1 else None


def load_stages():
    column = confirmed()
    if not column:
        direct.add("stage", bool(blocking))
        return
    for row in kept.rows("maintenance_stage"):
        cr.execute(
            "UPDATE maintenance_stage SET pan_confirmed = %s WHERE id = %s",
            (bool(row[column]), row["id"]),
        )
    kept.carried("maintenance_stage", {r["id"] for r in kept.rows("maintenance_stage")})


def load_time_off():
    """The time off a request has, and one for a request that should have it."""
    link = kept.pointing(LEAVES, REQUEST, "maintenance_request_id")
    if link:
        cr.execute(
            f"UPDATE maintenance_request r SET pan_leave_id = l.id FROM {kept._from(LEAVES)} k "
            f"JOIN {LEAVES} l ON l.id = k.id WHERE r.id = k.{link}"
        )
        kept.carried(LEAVES, {r["id"] for r in kept.rows(LEAVES) if r[link]})
    env.invalidate_all()
    for request in env[REQUEST].browse(sorted(blocking)).exists():
        if not request._pan_holds() or request.pan_leave_id:
            continue
        if not request.schedule_date or not request.schedule_end:
            direct.add("when")
            continue
        leave = env["resource.calendar.leaves"].create({
            "name": request.name, "time_type": "leave",
            "resource_id": request.pan_workcenter_id.resource_id.id,
            "date_from": request.schedule_date, "date_to": request.schedule_end,
        })  # fmt: skip
        cr.execute(
            "UPDATE maintenance_request SET pan_leave_id = %s WHERE id = %s",
            (leave.id, request.id),
        )
        kept.made("resource.calendar.leaves", leave.ids, "a work center that is blocked")
        direct.add("leave")


if direct.once("maintenance"):
    blocking = {
        r["id"] for r in kept.rows("maintenance_request") if r.get("block_workcenter")
    }  # fmt: skip
    fill(EQUIPMENT, "pan_workcenter_id", "workcenter_id", "mrp.workcenter")
    fill(REQUEST, "pan_workcenter_id", "workcenter_id", "mrp.workcenter")
    fill(REQUEST, "pan_production_id", "production_id", "mrp.production")
    fill(REQUEST, "pan_workorder_id", "workorder_id", "mrp.workorder")
    cr.execute(
        "UPDATE maintenance_request SET pan_block_workcenter = true WHERE id = ANY(%s)",
        (list(blocking),),
    )
    load_stages()
    load_time_off()
    for table in ("maintenance_equipment", "maintenance_request"):
        kept.carried(table, {r["id"] for r in kept.rows(table)})
    env.invalidate_all()
    direct.say()
