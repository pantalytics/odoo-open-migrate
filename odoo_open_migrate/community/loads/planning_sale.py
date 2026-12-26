"""The order line a shift is for into Open Planning: Sales (`pan_planning_sale`), after
planning.py brought the shifts.

The sales order follows from the line, and is stored: both are filled in. Employees do not see it,
so nothing of it is kept as sent.
"""

cr = env.cr
DONE = "planning_slot.sale_line_id"  # so that a second run leaves what a person changed since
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
        if n := sum(row[i] for row in rows):
            kept.note(f"Planning: {text.format(n)}")
    env.invalidate_all()


cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.carried WHERE name = %s LIMIT 1", [DONE])
if not cr.fetchall() and kept.has("planning_slot"):
    load_lines()
