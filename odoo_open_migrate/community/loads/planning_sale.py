"""The order line a shift is for, and which services are planned, into Open Planning: Sales
(`pan_planning_sale`), after planning.py brought the roles and the shifts.

The sales order follows from the line, and is stored: both are filled in. Employees do not see it,
so nothing of it is kept as sent.
"""

cr = env.cr
# So that a second run leaves what a person changed since.
DONE, SERVICES = "planning_slot.sale_line_id", "product_template.planning_enabled"
NOTES = """
{} shifts lost their order line: it is gone or of another company.
{} shifts had a sales order without a line. That is in the export only.
{} shifts are for a sales order. Turn on Plan Shifts on the services you plan, or their orders do
 not say what is still to be planned.
"""


def load_lines():
    line = kept.pointing("planning_slot", "sale.order.line", "sale_line_id")
    order = kept.pointing("planning_slot", "sale.order", "sale_order_id")
    line, order = (f's."{name}"::int' if name else "NULL::int" for name in (line, order))
    cr.execute(
        f"""
        CREATE TEMP TABLE pl_line ON COMMIT DROP AS
        SELECT s.id AS old, n.id AS new, {line} AS had, l.id AS line, l.order_id AS sale
          FROM {kept._from("planning_slot")} s
          JOIN {kept.SCHEMA}.moved m ON m.model = 'planning.slot' AND m.old = s.id
          JOIN pan_planning_shift n ON n.id = m.new
          LEFT JOIN sale_order_line l ON l.id = {line} AND l.company_id = n.company_id
         WHERE coalesce({line}, {order}) IS NOT NULL;
        UPDATE pan_planning_shift n SET sale_line_id = l.line, sale_order_id = l.sale
          FROM pl_line l WHERE l.new = n.id;
        SELECT old, had IS NOT NULL AND line IS NULL, had IS NULL, line IS NOT NULL FROM pl_line"""
    )
    rows = cr.fetchall()
    kept.carried(DONE, [row[0] for row in rows])
    for i, text in enumerate(NOTES.replace("\n ", " ").strip().splitlines(), 1):
        if i == 3 and "planning_enabled" in kept.columns("product_template"):
            continue  # load_services did
        if n := sum(row[i] for row in rows):
            kept.note(f"Planning: {text.format(n)}")
    env.invalidate_all()


def load_services():
    """Plan Shifts and the role of a service. A role that was not on a planned one stays too."""
    role = kept.pointing("product_template", "planning.role", "planning_role_id")
    rows = [r for r in kept.rows("product_template") if r.get("planning_enabled") or r.get(role)]
    here = kept.alive("product.template", {r["id"] for r in rows})
    roles = kept.now({("planning.role", r.get(role)) for r in rows})
    for row in rows:
        if row["id"] in here:
            _model, new = roles.get(("planning.role", row.get(role)), (None, None))
            cr.execute(
                "UPDATE product_template SET pan_is_planned = %s, pan_planning_role_id = %s "
                "WHERE id = %s",
                [bool(row.get("planning_enabled")), new, row["id"]],
            )
    kept.carried(SERVICES, here)
    env.invalidate_all()


def first_time(name):
    cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.carried WHERE name = %s LIMIT 1", [name])
    return not cr.fetchall()


if first_time(DONE) and kept.has("planning_slot"):
    load_lines()
if first_time(SERVICES) and "planning_enabled" in kept.columns("product_template"):
    load_services()
