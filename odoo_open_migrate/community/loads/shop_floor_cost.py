"""What people cost on a work order, into Open Shop Floor: Employee Cost (`pan_shop_floor_cost`).

A closed order was valued with what its people cost then. That stays beside the time, as it was:

    mrp.workcenter.productivity.employee_cost  pan_hourly_cost, of a closed order
    mrp.workorder.employee_costs_hour          pan_employee_costs_hour, of a closed order
    mrp.workcenter.employee_costs_hour         pan_cost_per_employee, the planned cost of a person,
                                               and pan_employee_cost on when it was above 0
    mrp.routing.workcenter.employee_ratio      pan_employee_ratio, how many people it takes
    these two together                         pan_planned_costs_hour, of a closed order

An open order costs what the Hourly Cost of each employee says when it is closed. With SQL, for
through Odoo the app would fill in what the employee costs today.
"""

env = env(context={**env.context, "active_test": False, "tracking_disable": True})
cr = env.cr
direct = Direct(kept, "Shop Floor", """
rate|{} work centers had a cost per hour for employees. That is the planned cost here. What is
 worked costs the Hourly Cost of each employee: check them, or choose Same for Everybody.
open|{} times on orders that are still open had another cost per hour than the employee has now. The
 order gets the Hourly Cost of the employee when it is closed.
""")  # fmt: skip


def load_centers():
    ids = set()
    if "employee_costs_hour" in kept.columns("mrp_workcenter"):
        ids = {r["id"] for r in kept.rows("mrp_workcenter") if (r["employee_costs_hour"] or 0) > 0}
        direct.add("rate", len(kept.alive("mrp.workcenter", ids)))
        cr.execute(
            "UPDATE mrp_workcenter c SET pan_cost_per_employee = k.employee_costs_hour "
            f"FROM {kept._from('mrp_workcenter')} k WHERE k.id = c.id "
            "AND k.employee_costs_hour > 0"
        )
    if with_times:
        cr.execute(
            "SELECT DISTINCT t.workcenter_id FROM mrp_workcenter_productivity t "
            f"JOIN {times} k ON k.id = t.id WHERE k.employee_cost > 0"
        )
        ids |= {i for (i,) in cr.fetchall()}
    cr.execute(
        "UPDATE mrp_workcenter SET pan_employee_cost = true WHERE id = ANY(%s)", (list(ids),)
    )


def load_ratios():
    if "employee_ratio" in kept.columns("mrp_routing_workcenter"):
        cr.execute(
            "UPDATE mrp_routing_workcenter o SET pan_employee_ratio = k.employee_ratio "
            f"FROM {kept._from('mrp_routing_workcenter')} k WHERE k.id = o.id "
            "AND k.employee_ratio >= 0 RETURNING o.id"
        )
        kept.carried("mrp_routing_workcenter", [i for (i,) in cr.fetchall()])


def load_closed():
    cr.execute(
        "UPDATE mrp_workorder w SET pan_planned_costs_hour = "
        "c.pan_cost_per_employee * coalesce(o.pan_employee_ratio, 1) "
        "FROM mrp_workorder x JOIN mrp_workcenter c ON c.id = x.workcenter_id "
        "JOIN mrp_production p ON p.id = x.production_id "
        "LEFT JOIN mrp_routing_workcenter o ON o.id = x.operation_id "
        "WHERE x.id = w.id AND p.state IN ('done', 'cancel') AND c.pan_cost_per_employee > 0"
    )
    closed = "p.id = w.production_id AND p.state IN ('done', 'cancel')"
    if with_times:
        cr.execute(
            "UPDATE mrp_workcenter_productivity t SET pan_hourly_cost = k.employee_cost "
            f"FROM {times} k, mrp_workorder w, mrp_production p WHERE k.id = t.id "
            f"AND w.id = t.workorder_id AND {closed} AND k.employee_cost IS NOT NULL"
        )
    if "employee_costs_hour" in kept.columns("mrp_workorder"):
        cr.execute(
            "UPDATE mrp_workorder w SET pan_employee_costs_hour = k.employee_costs_hour "
            f"FROM {kept._from('mrp_workorder')} k, mrp_production p "
            f"WHERE k.id = w.id AND {closed} AND k.employee_costs_hour IS NOT NULL"
        )


def compare_open():
    """Of an open order the app asks the employee again: say where that is another amount."""
    if not with_times:
        return
    cr.execute(
        f"SELECT k.id, k.employee_cost FROM {times} k "
        "JOIN mrp_workcenter_productivity t ON t.id = k.id "
        "JOIN mrp_workorder w ON w.id = t.workorder_id "
        "JOIN mrp_production p ON p.id = w.production_id "
        "WHERE p.state NOT IN ('done', 'cancel') AND k.employee_cost IS NOT NULL"
    )
    was = dict(cr.fetchall())
    for time in env["mrp.workcenter.productivity"].browse(was):
        direct.add("open", abs(time._pan_rate() - float(was[time.id])) >= 0.005)


if direct.once("shop_floor.cost"):
    times, with_times = None, False
    if "employee_cost" in kept.columns("mrp_workcenter_productivity"):
        times, with_times = kept._from("mrp_workcenter_productivity"), True
    load_centers()
    load_ratios()
    load_closed()
    env.invalidate_all()
    compare_open()
    direct.say()
