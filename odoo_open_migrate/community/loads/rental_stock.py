"""Rentals with Inventory into Open Rental: Inventory (`pan_rental_stock`), after rental_orders.py.

    res.company.rental_loc_id            Location of Rented Goods; what lies there stays there
    sale.order.line.reserved_lot_ids     Serial Numbers: which pieces the customer gets
    sale.order.line.pickedup_lot_ids     a Pick-up per piece, instead of one for the line
    sale.order.line.returned_lot_ids     a Return per piece
    done moves of a rented line to       linked to its Pick-up or Return, which gets the moment and
      and from that location               the serial number of the move

No stock moves here: what is at the customer is in that location already. A pick-up knows its
moves, so that the return in the app brings those same goods back from there. The app has one
serial number per pick-up, so a done move of several is split into one for each: together they
are the same quantity, value and date, on the same transfer.

A rental in the app never makes a transfer. One that is still open would count as goods that leave
for good, and move them a second time: its moves for rented lines are cancelled, and counted.
"""

from collections import Counter, defaultdict

DONE = "rental.stock"  # so that a second run leaves what a person changed since
env = env(context={**env.context, "active_test": False, "tracking_disable": True})
cr, count = env.cr, Counter()
NOTES = """
place|{} companies kept rented goods in a location inside a warehouse. It works, but choose one
 outside it: goods there look as if they are on the shelf.
gone|{} companies had no location for rented goods any more. The app makes one at the first pick-up.
open|{} open stock moves of rentals are cancelled: pick up and return on the order instead.
differs|{} rented lines say something else than Inventory about how many are at the customer. The
 order counts for what is away: check the stock of those products.
which|{} rented lines have goods with a lot or serial number of which it is not known which ones
 went out. The app asks for it at the return.
lots|{} serial numbers on rented lines are of another product, gone, or more than the line needs.
 They are in the export only.
"""


def fetch(query, *params):
    cr.execute(query, params)
    return cr.fetchall()


def load_places():
    rows = {r["id"]: r.get("rental_loc_id") for r in kept.rows("res_company")}
    alive = kept.alive("stock.location", rows.values())
    for company in env["res.company"].browse(sorted(kept.alive("res.company", rows))):
        place = env["stock.location"].browse(rows[company.id])
        if not place:
            continue
        if place.id not in alive or (place.company_id and place.company_id != company):
            count["gone"] += 1
            continue
        # In SQL: the app refuses to choose one in a warehouse, but works with one that is.
        count["place"] += bool(place.warehouse_id)
        cr.execute(
            "UPDATE res_company SET pan_rental_location_id = %s WHERE id = %s",
            (place.id, company.id),
        )
    env.invalidate_all()


def load_moves():
    """{line: {"pickup" or "return": [(move, lot or None, quantity, date)]}} of done moves."""
    out = defaultdict(lambda: {"pickup": [], "return": []})
    for line, back, *move in fetch(
        """
        SELECT m.sale_line_id, d.location_id = c.pan_rental_location_id, m.id, d.lot_id,
               sum(d.quantity_product_uom)::float, m.date
          FROM stock_move m JOIN stock_move_line d ON d.move_id = m.id
          JOIN sale_order_line l ON l.id = m.sale_line_id AND l.pan_is_rental
          JOIN res_company c ON c.id = l.company_id
         WHERE m.state = 'done' AND m.product_id = l.product_id AND d.quantity_product_uom > 0
               AND (d.location_id = c.pan_rental_location_id)
                   <> (d.location_dest_id = c.pan_rental_location_id)
         GROUP BY 1, 2, 3, 4 ORDER BY m.date, m.id, d.lot_id"""
    ):
        out[line]["return" if back else "pickup"].append(tuple(move))
    return out


def load_lots():
    """{field: {line: [lots of its product]}}"""
    product = dict(fetch("SELECT id, product_id FROM sale_order_line WHERE pan_is_rental"))
    of, out = dict(fetch("SELECT id, product_id FROM stock_lot")), {}
    for name in ("reserved_lot_ids", "pickedup_lot_ids", "returned_lot_ids"):
        out[name] = {}
        for line, lots in kept.linked("sale.order.line", name).items():
            if line in product:
                good = [lot for lot in lots if of.get(lot, 0) == product[line]]
                count["lots"] += len(lots) - len(good)
                out[name][line] = good
    return out


def total(moves):
    out = defaultdict(float)
    for _move, lot, quantity, _date in moves:
        out[lot] += quantity
    return out


def is_same(a, b):
    return abs(a - b) < 0.00001


def by_lot(line, moves, lots):
    """{lot or None: (picked up, returned)} of a line, by who knows it best."""
    out, back = total(moves["pickup"]), total(moves["return"])
    if (
        is_same(sum(out.values()), line["out"])
        and is_same(sum(back.values()), line["back"])
        and all(quantity <= out.get(lot, 0) + 0.00001 for lot, quantity in back.items())
    ):
        return {lot: (quantity, back.get(lot, 0)) for lot, quantity in out.items()}
    had = lots["pickedup_lot_ids"].get(line["id"], [])
    returned = lots["returned_lot_ids"].get(line["id"], [])
    if (
        is_same(len(had), line["out"])
        and is_same(len(returned), line["back"])
        and set(returned) <= set(had)
    ):
        return {lot: (1, int(lot in returned)) for lot in had}
    # Out and in again more often than the order says, by a correction: Inventory still knows
    # what is away now.
    away = {lot: q - back.get(lot, 0) for lot, q in out.items()}
    away = {lot: q for lot, q in away.items() if q > 0.00001}
    if is_same(sum(away.values()), line["out"] - line["back"]):
        what = {lot: (q, 0) for lot, q in away.items()}
        if is_same(len(set(returned) - away.keys()), line["back"]):
            return what | {lot: (1, 1) for lot in returned if lot not in away}
        had, _none = what.get(None, (0, 0))
        return what | {None: (had + line["back"], line["back"])}
    return {None: (line["out"], line["back"])}


def split(moves, wanted):
    """{(move, lot): move}: a done move for each lot, by copies of the one there was."""
    of = defaultdict(set)
    for kinds in moves.values():
        for move, lot, _quantity, _date in (*kinds["pickup"], *kinds["return"]):
            of[move].add(lot)
    out = {(move, lot): move for move, lots in of.items() for lot in lots}
    several = sorted(move for move, lots in of.items() if len(lots) > 1 and move in wanted)
    if not several:
        return out
    cr.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'stock_move' AND column_name <> 'id' "
        "AND is_generated = 'NEVER'"
    )
    columns = ", ".join(f'"{name}"' for name, _kind in cr.fetchall())
    parts = ["quantity", "product_qty", "product_uom_qty", "packaging_uom_qty", "weight", "value"]
    parts = [name for name in parts if f'"{name}"' in columns]
    made = []
    for move in several:
        parted = dict(
            fetch(
                "SELECT lot_id, sum(quantity_product_uom)::float FROM stock_move_line "
                "WHERE move_id = %s GROUP BY 1",
                move,
            )
        )
        whole = sum(parted.values())
        for lot in sorted(parted, key=lambda lot: lot or 0)[1:]:
            cr.execute(
                f"INSERT INTO stock_move ({columns}) SELECT {columns} FROM stock_move "
                "WHERE id = %s RETURNING id",
                (move,),
            )
            [new] = cr.fetchone()
            share = parted[lot] / whole
            whole -= parted[lot]
            # What the copy has, the first one no longer has: together what it was.
            some = ", ".join(
                f"{name} = round((o.{name} * %(share)s)::numeric, {2 if name == 'value' else 5})"
                for name in parts
            )
            cr.execute(
                f"UPDATE stock_move n SET {some} FROM stock_move o "
                "WHERE n.id = %(new)s AND o.id = %(move)s",
                {"share": share, "new": new, "move": move},
            )
            rest = ", ".join(f"{name} = o.{name} - n.{name}" for name in parts)
            cr.execute(
                f"UPDATE stock_move o SET {rest} FROM stock_move n WHERE n.id = %s AND o.id = %s",
                (new, move),
            )
            cr.execute(
                "UPDATE stock_move_line SET move_id = %s "
                "WHERE move_id = %s AND lot_id IS NOT DISTINCT FROM %s",
                (new, move, lot),
            )
            cr.execute(
                "INSERT INTO stock_move_move_rel (move_orig_id, move_dest_id) "
                "SELECT %s, move_dest_id FROM stock_move_move_rel WHERE move_orig_id = %s "
                "UNION SELECT move_orig_id, %s FROM stock_move_move_rel WHERE move_dest_id = %s",
                (new, move, new, move),
            )
            out[move, lot] = new
            made.append(new)
    kept.made("stock.move", made, "a serial number of its own, on the pick-up of a rental")
    return out


def hand_over(line, what, moves, now):
    """[(kind, lot, quantity, date, [(move, lot)])] of a line."""
    out = []
    for lot, (picked, back) in what.items():
        if picked <= 0:
            continue
        went, came = (
            [m for m in moves[kind] if m[1] == lot or (lot is None and m[1] not in what)]
            for kind in ("pickup", "return")
        )
        whole = is_same(sum(m[2] for m in went), picked)
        whole = whole and is_same(sum(m[2] for m in came), back)
        if whole and lot is None and any(m[1] for m in (*went, *came)):
            whole = False
        if whole:  # every move is a pick-up or a return of its own
            out += [("pickup", lot, m[2], m[3], [m[:2]]) for m in went]
            out += [("return", lot, m[2], m[3], [m[:2]]) for m in came]
            continue
        first = went[0][3] if went else line["picked"]
        last = max(came[-1][3] if came else line["returned"] or now, first)
        on_pickup = [m[:2] for m in (went if back else [*went, *came])]
        out.append(("pickup", lot, picked, first, on_pickup))
        if back:
            out.append(("return", lot, back, last, [m[:2] for m in came]))
    return [(k, lot, q, min(date, now), link) for k, lot, q, date, link in out]


def load_handovers(moves, lots):
    """One pick-up and return per piece or per move, in place of the one of the line."""
    now = cr.now().replace(microsecond=0)
    rows = fetch(
        """
        SELECT h.order_line_id, t.is_storable AND t.tracking <> 'none',
               coalesce(sum(h.quantity) FILTER (WHERE h.kind = 'pickup'), 0)::float,
               coalesce(sum(h.quantity) FILTER (WHERE h.kind = 'return'), 0)::float,
               min(h.date) FILTER (WHERE h.kind = 'pickup'),
               max(h.date) FILTER (WHERE h.kind = 'return'), t.is_storable
          FROM pan_rental_handover h JOIN product_product p ON p.id = h.product_id
          JOIN product_template t ON t.id = p.product_tmpl_id
         GROUP BY 1, 2, t.is_storable ORDER BY 1"""
    )
    todo = {}
    for i, tracked, out, back, picked, returned, storable in rows:
        line = {"id": i, "out": out, "back": back, "picked": picked, "returned": returned}
        mine = moves[i]
        what = by_lot(line, mine, lots)
        there = sum(total(mine["pickup"]).values()) - sum(total(mine["return"]).values())
        count["differs"] += storable and not is_same(there, out - back)
        count["which"] += bool(tracked and None in what)
        if what != {None: (out, back)} or mine["pickup"] or mine["return"]:
            todo[i] = hand_over(line, what, mine, now)
    named = {
        link[0] for made in todo.values() for _k, lot, *_r, links in made if lot for link in links
    }
    move_of = split({i: moves[i] for i in todo}, named)
    cr.execute("DELETE FROM pan_rental_handover WHERE order_line_id = ANY(%s)", (list(todo),))
    for i, made in todo.items():
        for kind, lot, quantity, date, links in made:
            cr.execute(
                """
                INSERT INTO pan_rental_handover (order_line_id, order_id, company_id, product_id,
                       kind, date, quantity, lot_id, undone, create_uid, write_uid, create_date,
                       write_date, warehouse_id)
                SELECT l.id, l.order_id, l.company_id, l.product_id, %s, %s, %s, %s, false, 1, 1,
                       %s, %s, o.warehouse_id
                  FROM sale_order_line l JOIN sale_order o ON o.id = l.order_id
                 WHERE l.id = %s RETURNING id""",
                (kind, date, quantity, lot, date, date, i),
            )
            [new] = cr.fetchone()
            cr.execute(
                "UPDATE stock_move SET pan_handover_id = %s WHERE id = ANY(%s)",
                (new, [move_of[link] for link in links]),
            )
    # A line that never went out by the order, and Inventory says something is there.
    known = {row[0] for row in rows}
    for line, kinds in moves.items():
        there = sum(total(kinds["pickup"]).values()) - sum(total(kinds["return"]).values())
        count["differs"] += line not in known and not is_same(there, 0)


def load_chosen(lots):
    """Which pieces a line is for: what it has, what it still gets, or what it brought back."""
    away, back = defaultdict(set), defaultdict(set)
    for line, lot, quantity in fetch(
        "SELECT order_line_id, lot_id, sum(CASE kind WHEN 'pickup' THEN quantity ELSE -quantity "
        "END)::float FROM pan_rental_handover WHERE lot_id IS NOT NULL GROUP BY 1, 2"
    ):
        (away if quantity > 0.00001 else back)[line].add(lot)
    rows = []
    lines = env["sale.order.line"].search([("pan_is_rental", "=", True)])
    for line in lines:
        chosen = lots["reserved_lot_ids"].get(line.id, [])
        mine = set(away[line.id])
        if line.state in ("sale", "cancel"):
            waiting = max(round(line._pan_get_waiting()), 0)
            left = [lot for lot in chosen if lot not in away[line.id] | back[line.id]]
            count["lots"] += max(len(left) - waiting, 0)
            mine |= set(left[:waiting]) if waiting else back[line.id]
        else:
            mine |= set(chosen)
        rows += [(line.id, lot) for lot in sorted(mine)]
    f = lines._fields["pan_lot_ids"]
    for row in rows:
        cr.execute(f'INSERT INTO "{f.relation}" ({f.column1}, {f.column2}) VALUES %s', (row,))


def cancel_open():
    """What is still planned for a rented line. The lines of the moves stay, for nothing."""
    moves = env["stock.move"].search(
        [("sale_line_id.pan_is_rental", "=", True), ("state", "not in", ("done", "cancel"))]
    )
    moves.move_line_ids.write({"quantity": 0, "picked": False})
    moves.write({"state": "cancel", "picked": False})
    count["open"] = len(moves)
    env.flush_all()


cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.carried WHERE name = %s", [DONE])
if not cr.fetchall() and "is_rental" in kept.columns("sale_order_line"):
    load_places()
    lots = load_lots()
    load_handovers(load_moves(), lots)
    env.invalidate_all()
    load_chosen(lots)
    cancel_open()
    env.invalidate_all()
    kept.carried(DONE, [1])
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(f"Rental: {text.format(count[key])}")
