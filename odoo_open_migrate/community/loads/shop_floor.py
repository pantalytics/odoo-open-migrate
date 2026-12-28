"""Enterprise's shop floor into Open Shop Floor (`pan_shop_floor`).

Orders, work orders and time are Community's own and stayed, with their amounts and their value.
What went is who:

    mrp.workcenter.employee_ids                pan_employee_ids, who can work there
    mrp.workorder.employee_assigned_ids        pan_assigned_employee_ids, who is asked to
    mrp.workcenter.productivity.employee_id    pan_employee_id, whose time it is
    mrp.production.log_note                    a note in the chatter of the order

Somebody who was clocked in still is, since the moment they started: nothing is stopped, booked or
rounded off. mrp.workorder.employee_ids, who works there now, is in those open times.

Operators Sign In is on for a company where people worked under another user than their own, or
where a work center has a list of its operators. It goes in with SQL: writing a time through Odoo
computes the work order and the cost of a closed order again.
"""

env = env(context={**env.context, "active_test": False, "tracking_disable": True})
cr = env.cr
CENTER, ORDER = "mrp.workcenter", "mrp.workorder"
direct = Direct(kept, "Shop Floor", """
clock|{} people were clocked in at a work order. Their time still runs, since they started.
gone|{} times or assignments named an employee that is not there any more. They are left out.
assigned|{} people were assigned to an open work order at a work center where they cannot work, or
 of another company. They are left out.
pin|{} operators have no PIN. They need one to sign in on the shop floor.
note|{} manufacturing orders had a note of the shop floor. It is in their chatter now.
ratio|{} operations said how many people they take. They have no cost for people, so that is not
 here.
type|{} operation types closed an order by themselves or filled in the lots. Here closing asks, and
 a lot is scanned or chosen.
activity|{} activities on bills of materials stay with their person, but a bill of materials does
 not show them here.
""")  # fmt: skip


def employees():
    cr.execute("SELECT id, company_id FROM hr_employee")
    return dict(cr.fetchall())


def load_centers():
    linked = kept.linked(CENTER, "employee_ids")
    here = kept.alive(CENTER, linked)
    pairs = {(c, e) for c, found in linked.items() for e in found if c in here}
    direct.add("gone", sum(e not in people for _c, e in pairs))
    direct.link(CENTER, "pan_employee_ids", {(c, e) for c, e in pairs if e in people})
    kept.carried(
        "mrp_workcenter", kept.alive(CENTER, {r["id"] for r in kept.rows("mrp_workcenter")})
    )


def load_assigned():
    linked = kept.linked(ORDER, "employee_assigned_ids")
    allowed = {}
    for center in env[CENTER].search([]):
        allowed[center.id] = set(center.pan_employee_ids.ids)
    cr.execute(
        "SELECT w.id, w.workcenter_id, p.company_id, p.state IN ('done', 'cancel') "
        "FROM mrp_workorder w JOIN mrp_production p ON p.id = w.production_id "
        "WHERE w.id = ANY(%s)",
        (list(linked),),
    )
    pairs = set()
    for order, center, company, closed in cr.fetchall():
        for who in linked[order]:
            if who not in people:
                direct.add("gone")
            elif closed or (who in (allowed[center] or people) and people[who] in (None, company)):
                pairs.add((order, who))
            else:
                direct.add("assigned")
    direct.link(ORDER, "pan_assigned_employee_ids", pairs)


def load_times():
    if "employee_id" not in kept.columns("mrp_workcenter_productivity"):
        return
    times = kept._from("mrp_workcenter_productivity")
    cr.execute(
        "UPDATE mrp_workcenter_productivity t SET pan_employee_id = e.id "
        f"FROM {times} k JOIN hr_employee e ON e.id = k.employee_id WHERE k.id = t.id "
        "RETURNING t.id, t.date_end IS NULL"
    )
    found = cr.fetchall()
    kept.carried("mrp_workcenter_productivity", [i for i, _open in found])
    cr.execute(
        f"SELECT count(*) FROM {times} k JOIN mrp_workcenter_productivity t ON t.id = k.id "
        "WHERE k.employee_id IS NOT NULL AND t.pan_employee_id IS NULL"
    )
    direct.add("gone", cr.fetchone()[0])


def sign_in():
    """Where people worked with a name of their own, a colleague's screen or a list of who may."""
    allowed = env[CENTER]._fields["pan_employee_ids"]
    cr.execute(
        "SELECT DISTINCT t.company_id FROM mrp_workcenter_productivity t "
        "JOIN hr_employee e ON e.id = t.pan_employee_id "
        "WHERE e.user_id IS DISTINCT FROM t.user_id "
        f"UNION SELECT c.company_id FROM {allowed.relation} r "
        f"JOIN mrp_workcenter c ON c.id = r.{allowed.column1}"
    )
    companies = env["res.company"].browse([i for (i,) in cr.fetchall() if i])
    companies.write({"pan_shop_floor_sign_in": True})
    cr.execute(
        "SELECT DISTINCT t.pan_employee_id FROM mrp_workcenter_productivity t "
        "WHERE t.pan_employee_id IS NOT NULL AND t.company_id = ANY(%s) "
        f"UNION SELECT {allowed.column2} FROM {allowed.relation}",
        (companies.ids,),
    )
    who = env["hr.employee"].browse([i for (i,) in cr.fetchall()])
    direct.add("pin", len(who.filtered(lambda e: e.active and not e.pin)))


def load_notes():
    rows = {r["id"]: r["log_note"] for r in kept.rows("mrp_production") if r.get("log_note")}
    orders = env["mrp.production"].browse(kept.alive("mrp.production", rows))
    made = [order._message_log(body=plaintext2html(rows[order.id])).id for order in orders]
    kept.made("mail.message", made, "a note of the shop floor")
    kept.carried("mrp_production", orders.ids)
    direct.add("note", len(made))


def name_the_rest():
    with_cost = "pan_employee_ratio" in env["mrp.routing.workcenter"]._fields
    for table, names, key in (
        ("mrp_routing_workcenter", {"employee_ratio"}, "ratio"),
        ("stock_picking_type", {"auto_close_production", "prefill_shop_floor_lots"}, "type"),
    ):
        # An operation takes one person unless somebody said something else.
        if key == "ratio" and with_cost:
            continue  # shop_floor_cost.py
        nothing = (None, False, 1) if key == "ratio" else (None, False)
        rows = kept.rows(table) if names & kept.columns(table) else []
        direct.add(key, sum(any(r.get(n) not in nothing for n in names) for r in rows))
    cr.execute("SELECT count(*) FROM mail_activity WHERE res_model = 'mrp.bom'")
    direct.add("activity", cr.fetchone()[0])
    cr.execute(
        "SELECT count(*) FROM mrp_workcenter_productivity WHERE date_end IS NULL "
        "AND workorder_id IS NOT NULL"
    )
    direct.add("clock", cr.fetchone()[0])


if direct.once("shop_floor"):
    from odoo.tools import plaintext2html

    people = employees()
    load_centers()
    load_assigned()
    kept.carried("mrp_workorder", kept.alive(ORDER, {r["id"] for r in kept.rows("mrp_workorder")}))
    load_times()
    sign_in()
    load_notes()
    name_the_rest()
    env.invalidate_all()
    direct.say()
