"""Quality check 13 after Enterprise's Rental: what its load scripts change on Community's records.

A rental in Open Rental never makes a transfer, and has one serial number per pick-up. So three
things differ on purpose, and each is named by id only when it adds up:

- a rented line counts what was picked up on the order, not by its moves;
- a move that was still to do for one is cancelled: what it held is free again, that and no more;
- a done move of several serial numbers is one per number: together the same quantity and value.
"""

from collections import defaultdict

SAME = ["product_id", "sale_line_id", "picking_id", "state", "location_id", "location_dest_id"]
PARTS = ["quantity", "product_qty", "product_uom_qty", "packaging_uom_qty", "weight", "value"]


def _some(ids) -> str:
    return ", ".join(map(str, sorted(ids))) or "0"


def named(cmp, columns: dict[str, dict]) -> dict[tuple[str, str], set[int]]:
    """{(table, column): the ids it may differ on}. `columns`: the backup's, per table."""
    if "is_rental" not in columns.get("sale_order_line", ()):
        return {}
    if "pan_rental_handover" not in cmp.tables("work"):
        return {}
    had = cmp.q("ref", "SELECT id, order_id FROM sale_order_line WHERE is_rental")
    now = cmp.q("work", "SELECT id, order_id FROM sale_order_line WHERE pan_is_rental")
    lines = {r["id"] for r in had} & {r["id"] for r in now}
    out = defaultdict(set)
    out["sale_order_line", "qty_delivered_method"] = lines
    if cmp.both("stock_move", "stock_move_line", "stock_quant"):
        _cancelled(cmp, columns, lines, out)
        _split(cmp, columns, out)
    return dict(out)


def _cancelled(cmp, columns, lines: set[int], out) -> None:
    todo = cmp.q(
        "ref",
        "SELECT id, picking_id, sale_line_id FROM stock_move "
        f"WHERE sale_line_id IN ({_some(lines)}) AND state NOT IN ('done', 'cancel')",
    )
    ids = _some(r["id"] for r in todo)
    sql = f"SELECT id FROM stock_move WHERE state = 'cancel' AND id IN ({ids})"
    done = {r["id"] for r in cmp.q("work", sql)}
    todo = [r for r in todo if r["id"] in done]
    if not todo:
        return
    for column in ("state", "quantity", "picked"):
        out["stock_move", column] |= done
    out["stock_picking", "state"] = {r["picking_id"] for r in todo if r["picking_id"]}
    ids = _some(r["sale_line_id"] for r in todo)
    orders = f"SELECT order_id AS id FROM sale_order_line WHERE id IN ({ids})"
    out["sale_order", "delivery_status"] = {r["id"] for r in cmp.q("ref", orders)}
    held = "quantity_product_uom"
    if held not in columns.get("stock_move_line", ()):
        held = "reserved_qty"  # 16.0
    rows = cmp.q(
        "ref",
        f"SELECT id, product_id, location_id, lot_id, {held} AS held FROM stock_move_line "
        f"WHERE move_id IN ({_some(done)})",
    )
    for column in ("state", "quantity", "quantity_product_uom", "picked"):
        out["stock_move_line", column] = {r["id"] for r in rows}
    freed = defaultdict(float)
    for r in rows:
        freed[r["product_id"], r["location_id"], r["lot_id"]] += float(r["held"] or 0)
    sql = (
        "SELECT id, product_id, location_id, lot_id, reserved_quantity AS held FROM stock_quant "
        f"WHERE product_id IN ({_some({key[0] for key in freed})})"
    )
    quants, less = defaultdict(set), defaultdict(float)
    for db, sign in (("ref", 1), ("work", -1)):
        for r in cmp.q(db, sql):
            key = (r["product_id"], r["location_id"], r["lot_id"])
            quants[key].add(r["id"])
            less[key] += sign * float(r["held"] or 0)
    for key, quantity in freed.items():
        if abs(quantity - less[key]) < 0.00001:
            out["stock_quant", "reserved_quantity"] |= quants[key]


def _split(cmp, columns, out) -> None:
    said = cmp.runner.settled(cmp.job_dir).get("expected", {}).get("made", {})
    made = {i for _why, ids in said.get("stock.move", []) for i in ids}
    if not made:
        return
    moved = f"SELECT id, move_id FROM stock_move_line WHERE move_id IN ({_some(made)})"
    to = {r["id"]: r["move_id"] for r in cmp.q("work", moved)}
    was = f"SELECT id, move_id FROM stock_move_line WHERE id IN ({_some(to)})"
    of = {r["id"]: r["move_id"] for r in cmp.q("ref", was)}
    parts = [c for c in PARTS if c in columns.get("stock_move", ())]
    names = ", ".join(["id", *SAME, *(f"coalesce({c}, 0)::float AS {c}" for c in parts)])
    sql = "SELECT {} FROM stock_move WHERE id IN ({})"
    before = {r["id"]: r for r in cmp.q("ref", sql.format(names, _some(of.values())))}
    after = cmp.q("work", sql.format(names, _some({*of.values(), *made})))
    after = {r["id"]: r for r in after}
    for move, old in before.items():
        lines = {line for line, first in of.items() if first == move}
        group = [after[i] for i in {move, *(to[line] for line in lines)} if i in after]
        same = all(r[c] == old[c] for r in group for c in SAME)
        if same and all(abs(sum(r[c] for r in group) - old[c]) < 0.00001 for c in parts):
            out["stock_move_line", "move_id"] |= lines
            for c in parts:
                out["stock_move", c].add(move)
