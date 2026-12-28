"""Enterprise's rental orders into Open Rental (`pan_rental`), after rental.py.

    sale.order                    the same record, a rental now
      is_rental_order             Rental
      rental_start_date           Pick-up
      rental_return_date          Return
    sale.order.line               the same record
      is_rental                   Rented, and whether it is picked up: goods are, a service only
                                  when it was
      qty_delivered (Community's) a Pick-up of so many
      qty_returned                a Return of so many
    the product for late costs    the costs of the line, when only one is rented on the order

Prices, amounts, taxes and invoices are not written: those are Community's columns and stayed.
rental_status and next_action_date follow from the pick-ups and returns, and reservation_begin
from the preparation time: the app works them out itself.

Enterprise's columns do not say when something was picked up or returned. The period of the order
does, as far as it has passed; rental_stock.py has the real moment where stock moved. Nobody is
named as the one who did it.

An order without a period, or with a return that is not after the pick-up, cannot be a rental
here: it stays an ordinary sales order, and is counted.
"""

from collections import Counter

DONE = "rental.orders"  # so that a second run leaves what a person changed since
BATCH = 1000
env = env(context={**env.context, "active_test": False, "tracking_disable": True})
cr, count = env.cr, Counter()
NOTES = """
period|{} rental orders had no pick-up and return, or a return that was not after the pick-up. They
 are ordinary sales orders now, their dates are in the export only.
lost|{} of those have goods that are not back. Nobody can return them on the order: see to them
 by hand.
moment|{} pick-ups and returns have the moment of the order's period, unless stock moved for them:
 the old Odoo did not say when it really was.
more|{} order lines had more returned than picked up. What is returned here is what was picked up.
cancel|{} cancelled rentals still have goods at the customer. They count as away until somebody
 sets the order to quotation, confirms it and returns them.
late|{} lines with late costs are on an order with more than one rented line. They stay ordinary
 lines: which one they were for is not known.
"""


def fetch(query, *params):
    cr.execute(query, params)
    return cr.fetchall()


def load_orders():
    """The orders that are a rental from now on."""
    lines = kept.columns("sale_order_line")
    rented = "false"
    if "is_rental" in lines:
        rented = (
            f"EXISTS (SELECT 1 FROM {kept._from('sale_order_line')} r JOIN sale_order_line l "
            "ON l.id = r.id WHERE l.order_id = o.id AND r.is_rental)"
        )
    columns = kept.columns("sale_order")
    start, stop = (
        f"k.{name}::timestamp" if name in columns else "NULL::timestamp"
        for name in ("rental_start_date", "rental_return_date")
    )
    cr.execute(
        f"""
        CREATE TEMP TABLE r_order ON COMMIT DROP AS
        SELECT o.id, {start} AS start, {stop} AS stop
          FROM sale_order o JOIN {kept._from("sale_order")} k ON k.id = o.id
         WHERE k.is_rental_order OR {rented};
        CREATE TEMP TABLE r_no ON COMMIT DROP AS
        SELECT id FROM r_order WHERE (stop > start) IS NOT TRUE;
        DELETE FROM r_order WHERE id IN (SELECT id FROM r_no);
        ANALYZE r_order;
        UPDATE sale_order o SET pan_is_rental = true, pan_rental_start = r.start,
               pan_rental_stop = r.stop FROM r_order r WHERE r.id = o.id;
        UPDATE sale_order_line l SET pan_rental_start = r.start, pan_rental_stop = r.stop
          FROM r_order r WHERE r.id = l.order_id"""
    )
    kept.carried("sale_order", [i for (i,) in fetch("SELECT id FROM r_order")])
    count["period"] = fetch("SELECT count(*) FROM r_no")[0][0]
    if {"is_rental", "qty_returned"} <= lines:
        count["lost"] = fetch(
            f"SELECT count(DISTINCT l.order_id) FROM sale_order_line l JOIN r_no n "
            f"ON n.id = l.order_id JOIN {kept._from('sale_order_line')} k ON k.id = l.id "
            "WHERE k.is_rental AND l.qty_delivered > coalesce(k.qty_returned, 0)"
        )[0][0]


def load_lines():
    """The rented lines: [(id, order state, picked up, returned, start, stop, units)]."""
    if "is_rental" not in kept.columns("sale_order_line"):
        return []
    back = "k.qty_returned" if "qty_returned" in kept.columns("sale_order_line") else "0"
    rows = fetch(
        f"""
        UPDATE sale_order_line l SET pan_is_rental = true, qty_delivered_method = 'pan_rental',
               pan_has_pickup = t.type <> 'service' OR coalesce(l.qty_delivered, 0) > 0
          FROM {kept._from("sale_order_line")} k, r_order r, product_product p, product_template t
         WHERE k.id = l.id AND r.id = l.order_id AND k.is_rental AND l.display_type IS NULL
               AND l.is_downpayment IS NOT TRUE AND p.id = l.product_id
               AND t.id = p.product_tmpl_id
        RETURNING l.id, l.state, coalesce(l.qty_delivered, 0)::float, coalesce({back}, 0)::float,
                  r.start, r.stop, l.product_uom_id, t.uom_id"""
    )
    kept.carried("sale_order_line", [row[0] for row in rows])
    return rows


def hand_over(rows):
    """A pick-up and a return per line, in the unit of the product."""
    now, out, units = env.cr.now().replace(microsecond=0), [], {}
    for line, state, picked, back, start, stop, unit, base in rows:
        if picked <= 0:
            count["more"] += back > 0
            continue
        if back > picked:
            count["more"] += 1
            back = picked
        if (unit, base) not in units:
            units[unit, base] = [env["uom.uom"].browse(u or base) for u in (unit, base)]
        mine, theirs = units[unit, base]
        left = min(start, now)
        for kind, quantity, date in (
            ("pickup", picked, left),
            ("return", back, max(min(stop, now), left)),
        ):
            quantity = mine._compute_quantity(quantity, theirs, round=False)
            if quantity > 0:
                out.append((line, kind, date, quantity))
        count["cancel"] += state == "cancel" and picked > back
    cr.execute(
        "CREATE TEMP TABLE r_over (line int, kind text, date timestamp, quantity numeric) "
        "ON COMMIT DROP"
    )
    for at in range(0, len(out), BATCH):
        part = out[at : at + BATCH]
        cr.execute(
            f"INSERT INTO r_over VALUES {', '.join(['%s'] * len(part))}",
            [tuple(row) for row in part],
        )
    cr.execute(
        """
        INSERT INTO pan_rental_handover (order_line_id, order_id, company_id, product_id, kind,
               date, quantity, undone, create_uid, write_uid, create_date, write_date)
        SELECT l.id, l.order_id, l.company_id, l.product_id, o.kind, o.date, o.quantity, false,
               1, 1, o.date, o.date
          FROM r_over o JOIN sale_order_line l ON l.id = o.line ORDER BY o.date, l.id, o.kind"""
    )
    count["moment"] = cr.rowcount


def link_costs():
    """Late costs are of the rented line, when there is only one on the order."""
    costs = fetch(
        """
        SELECT l.id, (SELECT array_agg(r.id) FROM sale_order_line r
                       WHERE r.order_id = l.order_id AND r.pan_is_rental)
          FROM sale_order_line l JOIN r_order o ON o.id = l.order_id
          JOIN res_company c ON c.id = l.company_id AND c.pan_rental_cost_product_id = l.product_id
         WHERE l.pan_is_rental IS NOT TRUE AND l.display_type IS NULL"""
    )
    for cost, lines in costs:
        if lines and len(lines) == 1:
            cr.execute(
                "UPDATE sale_order_line SET pan_cost_kind = 'late', pan_cost_of_id = %s "
                "WHERE id = %s",
                (lines[0], cost),
            )
        else:
            count["late"] += 1


def link_shifts():
    """A shift of Planning that was made for a rented line knows the period it was made for."""
    model = env.get("pan.planning.shift")
    if model is None or not {"sale_line_id", "pan_rental_start"} <= model._fields.keys():
        return
    cr.execute(
        """
        UPDATE pan_planning_shift s SET pan_rental_start = o.pan_rental_start,
               pan_rental_stop = o.pan_rental_stop
          FROM sale_order_line l JOIN r_order r ON r.id = l.order_id
          JOIN sale_order o ON o.id = r.id
         WHERE l.id = s.sale_line_id AND l.pan_is_rental AND s.pan_rental_start IS NULL
               AND s.start < o.pan_rental_stop AND s.stop > o.pan_rental_start"""
    )


def settle(model, ids, names):
    """What the app works out itself of what was written in SQL. Nobody changed the records."""
    table = env[model]._table
    for at in range(0, len(ids), BATCH):
        records = env[model].browse(ids[at : at + BATCH])
        cr.execute(
            f"CREATE TEMP TABLE r_when AS SELECT id, write_date, write_uid FROM {table} "
            "WHERE id = ANY(%s)",
            (records.ids,),
        )
        for name in names.split():
            env.add_to_compute(records._fields[name], records)
        env.flush_all()
        cr.execute(
            f"UPDATE {table} t SET write_date = w.write_date, write_uid = w.write_uid "
            "FROM r_when w WHERE w.id = t.id; DROP TABLE r_when"
        )
        env.invalidate_all()


cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.carried WHERE name = %s", [DONE])
if not cr.fetchall() and "is_rental_order" in kept.columns("sale_order"):
    load_orders()
    rows = load_lines()
    hand_over(rows)
    link_costs()
    link_shifts()
    env.invalidate_all()
    settle("sale.order.line", [row[0] for row in rows], "pan_qty_returned pan_qty_lost pan_qty_out")
    orders = [i for (i,) in fetch("SELECT id FROM r_order ORDER BY id")]
    settle(
        "sale.order", orders,
        "pan_rental_status pan_next_action_date pan_can_pickup pan_can_return",
    )  # fmt: skip
    kept.carried(DONE, [1])
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(f"Rental: {text.format(count[key])}")
