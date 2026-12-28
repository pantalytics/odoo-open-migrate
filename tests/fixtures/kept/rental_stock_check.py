# What rental_stock.sql has to look like in Open Rental: Inventory and Website, and that it goes on.
from datetime import timedelta

env = env(context={**env.context, "active_test": False})
cr = env.cr


def rows(sql):
    cr.execute(sql)
    return cr.fetchall()


company, place = env["res.company"].browse(1), env["stock.location"].browse(9050)
shelf = env["stock.warehouse"].search([], limit=1).lot_stock_id
assert company.pan_rental_location_id == place
assert company.pan_closed_sun and not company.pan_closed_mon
assert (company.pan_rental_min_duration, company.pan_rental_min_unit) == (2, "week")
assert company.pan_rental_tz == "Europe/Brussels"

line = {i: env["sale.order.line"].browse(9800 + i) for i in range(1, 11)}
over = {
    i: sorted((h.kind, h.lot_id.id or 0, h.quantity, len(h.move_ids)) for h in x.pan_handover_ids)
    for i, x in line.items()
}
assert over[1] == [
    ("pickup", 9301, 1, 1), ("pickup", 9302, 1, 1), ("pickup", 9303, 1, 1), ("return", 9302, 1, 1),
], over[1]  # fmt: skip
assert over[2] == [("pickup", 0, 2, 1), ("pickup", 0, 3, 1), ("return", 0, 2, 1)], over[2]
assert over[3] == [("pickup", 9341, 1, 0)], over[3]
assert over[4] == [("pickup", 9305, 1, 1)], over[4]
assert over[5] == [("pickup", 0, 1, 2), ("pickup", 9307, 1, 1), ("return", 0, 1, 2)], over[5]
assert over[6] == [("pickup", 9331, 4, 1), ("pickup", 9332, 6, 1), ("return", 9331, 3, 1)], over[6]
assert over[7] == over[9] == []
assert over[8] == [("pickup", 0, 2, 0), ("return", 0, 2, 0)], over[8]
assert over[10] == [("pickup", 0, 12, 1)]
for x in env["pan.rental.handover"].search([]):  # the moment of the move
    assert not x.move_ids or x.date in x.move_ids.mapped("date")
out = {i: (x.qty_delivered, x.pan_qty_returned, x.pan_qty_out) for i, x in line.items()}
assert out == {
    1: (3, 1, 2), 2: (5, 2, 3), 3: (1, 0, 1), 4: (1, 0, 1), 5: (2, 1, 1), 6: (10, 3, 7), 7: (0, 0, 0),
    8: (2, 2, 0), 9: (0, 0, 0), 10: (1, 0, 1),
}, out  # fmt: skip

# ---- which pieces: what is away, what is still to come, what was chosen on a quotation
lots = {i: x.pan_lot_ids.ids for i, x in line.items()}
assert sorted(lots[1]) == [9301, 9302, 9303] and lots[4] == [9305] and lots[9] == [9313], lots
assert sorted(lots[7]) == [9310, 9311], lots

# ---- the moves: split per number, together what they were, and nothing went anywhere
assert not rows(
    "SELECT 1 FROM before_quants b FULL JOIN stock_quant q ON q.id = b.id "
    "WHERE (b.product_id, b.location_id, b.lot_id, b.quantity) IS DISTINCT FROM "
    "(q.product_id, q.location_id, q.lot_id, q.quantity)"
)
made = [i for (i,) in rows("SELECT id FROM oom_enterprise.made WHERE model = 'stock.move'")]
assert len(made) == 4  # two of the drills, one of the two there and back, one of the paint
drill = line[1].pan_handover_ids.filtered(lambda h: h.kind == "pickup").move_ids
assert len(drill) == 3 and drill.mapped("quantity") == [1, 1, 1] == drill.mapped("product_uom_qty")
assert sorted(drill.mapped("value")) == [33.33, 33.33, 33.34], drill.mapped("value")
assert all(len(m.move_line_ids) == 1 for m in drill) and set(drill.mapped("reference")) == {"WH/1"}
for names in ("product_uom_qty", "product_qty", "quantity", "value"):
    was, now = (
        rows(f"SELECT sum({names}) FROM {t} WHERE state = 'done'")
        for t in ("before_moves", "stock_move")
    )
    assert was == now, names

# ---- the transfer that was still to do is cancelled, and its goods are free for the pick-up
move = env["stock.move"].browse(9150)
assert move.state == "cancel" == move.picking_id.state and len(move.move_line_ids) == 2
assert not env["stock.quant"].search_count([("reserved_quantity", "!=", 0)])
assert (
    not env["product.product"]
    .browse(9501)
    ._pan_get_deliveries(env.cr.now() + timedelta(days=99), company)
)


# ---- what is free: 50 chairs, 20 drills, whatever is where
def free(product, first, last):
    now = env.cr.now()
    product = env["product.product"].browse(product)
    period = (now + timedelta(days=d) for d in (first, last))
    return product._pan_get_free(*period, company)[product]


pieces = env["product.product"].browse((9501, 9502, 9503))._pan_get_pieces(company)
assert sorted(pieces.values()) == [16, 20, 50], pieces
assert free(9502, 0, 1) == 35 and free(9502, 6, 7) == 50
assert free(9501, 0, 1) == 16 and free(9501, 4.9, 5.1) == 18 and free(9501, 8, 9) == 20


# ---- the rentals go on, and stock moves once
def there(product, where, lot=None):
    found = env["stock.quant"].search([
        ("product_id", "=", product), ("location_id", "=", where.id), ("lot_id", "=", lot),
    ])  # fmt: skip
    return sum(found.mapped("quantity"))


def back(i, quantity, lot=None):
    line[i].order_id._pan_hand_over("return", [(line[i], quantity, {"lot_id": lot} if lot else {})])


before = env["stock.move"].search([])
back(1, 1, 9303)
assert (there(9501, shelf, 9303), there(9501, place, 9303)) == (1, 0)
back(1, 1, 9301)
assert (there(9501, shelf, 9301), there(9501, place, 9301)) == (1, 0)
back(2, 3)
assert (there(9502, shelf), there(9502, place)) == (38, 12)
back(4, 1, 9305)
back(5, 1, 9307)
assert (there(9501, shelf, 9307), there(9501, shelf, 9306)) == (1, 1)
back(6, 6, 9332)
assert (there(9503, shelf, 9332), there(9503, place, 9332), there(9503, place, 9331)) == (6, 0, 1)
back(10, 12)
assert (there(9502, shelf), there(9502, place)) == (50, 0)
assert {line[i].order_id.pan_rental_status for i in (1, 2, 4, 5, 10)} == {"returned"}
after = env["stock.move"].search([]) - before
assert set(after.location_id.ids) == {place.id}  # nothing was found that Inventory did not have
# A pick-up that never was: that piece only, and what it brought back first.
taken = line[1].pan_handover_ids.filtered(lambda h: h.lot_id.id == 9302 and h.kind == "return")
taken.action_undo()
assert (there(9501, shelf, 9302), there(9501, place, 9302)) == (0, 1)
line[1].pan_handover_ids.filtered(
    lambda h: h.lot_id.id == 9302 and h.kind == "pickup"
).action_undo()
assert (there(9501, shelf, 9302), there(9501, place, 9302)) == (1, 0)
# What was reserved goes out, by the pieces that were chosen.
line[7].order_id._pan_hand_over("pickup", [(line[7], 1, {"lot_id": i}) for i in (9310, 9311)])
assert there(9501, place, 9310) == 1 and line[7].order_id.pan_rental_status == "return"
line[9].order_id.action_confirm()
assert line[9].pan_lot_ids.ids == [9313]
env.flush_all()
cr.rollback()
