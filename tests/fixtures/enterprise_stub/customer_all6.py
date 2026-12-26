# ---- rental: one order in every state, with serial numbers, transfers, late costs and invoices
yard = new("stock.location", name="At customers", usage="internal", company_id=company.id)
shelf = env["stock.warehouse"].search([("company_id", "=", company.id)], limit=1).lot_stock_id
stocked = {"is_storable": True} if V >= 18 else {"type": "product" if V < 18 else "consu"}
late_cost = new("product.product", name="Late return", type="service", taxes_id=False)
drill = new("product.product", name="Hire drill", tracking="serial", taxes_id=False, **stocked)
bench_seat = new("product.product", name="Hire bench", taxes_id=False, **stocked)
tent = new("product.product", name="Hire tent", type="consu", taxes_id=False)
rents = drill | bench_seat | tent
for rent in rents:
    rent.product_tmpl_id.write({"rent_ok": True, "extra_daily": 30, "extra_hourly": 4})
drill.product_tmpl_id.preparation_time = 1.5
company.write(
    {
        "extra_day": 40,
        "extra_hour": 5,
        "extra_product": late_cost.id,
        "rental_loc_id": yard.id,
        "padding_time": 1,
        "renting_forbidden_sun": True,
        "renting_minimal_time_duration": 2,
        "renting_minimal_time_unit": "day",
    }
)
env["website"].search([]).tz = "Europe/Brussels"
by_day = new("sale.temporal.recurrence", name="By the day", unit="day", duration=1)
by_season = new("sale.temporal.recurrence", name="Season", unit="month", duration=3)
for rent, period, amount in (
    (drill, by_day, 25.5),
    (bench_seat, by_day, 4),
    (tent, by_season, 900),
):
    new(
        "product.pricing",
        product_template_id=rent.product_tmpl_id.id,
        recurrence_id=period.id,
        price=amount,
        currency_id=company.currency_id.id,
        product_variant_ids=[(6, 0, rent.ids if rent == tent else [])],
    )
drills = env["stock.lot"].create(
    [{"name": f"DRILL-{n}", "product_id": drill.id, "company_id": company.id} for n in range(1, 9)]
)
for piece, how_many, number in [(drill, 1, lot) for lot in drills] + [(bench_seat, 40, False)]:
    counted = {"product_id": piece.id, "location_id": shelf.id, "inventory_quantity": how_many}
    if number:
        counted["lot_id"] = number.id
    env["stock.quant"].with_context(inventory_mode=True).create(counted).action_apply_inventory()
noon = datetime.combine(today, datetime.min.time()) + timedelta(hours=10)


def rent_out(number, start, stop, pieces, status, confirm=True):
    """pieces: [(product, quantity, price, picked up, returned)]"""
    lines = [
        (
            0,
            0,
            {"product_id": p.id, "product_uom_qty": n, "price_unit": price, "is_rental": rent_ok},
        )
        for p, n, price, _out, _back in pieces
        for rent_ok in [p in rents]
    ]
    made = new(
        "sale.order",
        name=number,
        partner_id=bakery.id,
        is_rental_order=True,
        rental_start_date=noon + timedelta(days=start),
        rental_return_date=noon + timedelta(days=stop),
        order_line=lines,
    )
    if confirm:
        made.action_confirm()
    at(made, rental_status=status)
    for one_line, (_p, _n, _price, out, back) in zip(made.order_line, pieces, strict=True):
        at(one_line, qty_delivered=out, qty_returned=back)
    return made


def bring(one_line, quantity, back, days, lots=(), done=True):
    """The move between the shelf and the location of rented goods."""
    there, to = (yard, shelf) if back else (shelf, yard)
    ways = {"location_id": there.id, "location_dest_id": to.id}
    unit = one_line.product_id.uom_id.id
    counted = "quantity" if V >= 17 else "qty_done"
    each = {**ways, "product_id": one_line.product_id.id, "product_uom_id": unit}
    parts = [{**each, "lot_id": lot.id, counted: 1} for lot in lots] or [
        {**each, counted: quantity}
    ]
    values = {
        "product_id": one_line.product_id.id,
        "product_uom": unit,
        "product_uom_qty": quantity,
    }
    values |= {"name": one_line.name} if V < 19 else {}
    if not done:
        kind = shelf.warehouse_id.out_type_id
        values["picking_id"] = new("stock.picking", picking_type_id=kind.id, **ways).id
        values["sale_line_id"] = one_line.id
    move = new("stock.move", **values, **ways, move_line_ids=[(0, 0, part) for part in parts])
    if not done:
        move.picking_id.action_confirm()
        return move
    move.write({"picked": True} if V >= 17 else {})
    move._action_done()
    at(move, date=noon - timedelta(days=days), sale_line_id=one_line.id)
    return move


wish = rent_out("RENT/1", 5, 7, [(drill, 1, 51, 0, 0)], "draft", confirm=False)
wish.order_line.reserved_lot_ids = drills[7]
booked = rent_out("RENT/2", 5, 7, [(drill, 2, 51, 0, 0), (tent, 1, 900, 0, 0)], "pickup")
booked.order_line[0].reserved_lot_ids = drills[4:6]
bring(booked.order_line[0], 2, False, 0, drills[4:6], done=False)
running = rent_out(
    "RENT/3", -3, 4, [(drill, 3, 178.5, 3, 1), (bench_seat, 10, 28, 10, 4)], "return"
)
running.order_line[0].write(
    {
        "pickedup_lot_ids": [(6, 0, drills[:3].ids)],
        "returned_lot_ids": [(6, 0, drills[1].ids)],
    }
)
bring(running.order_line[0], 3, False, 3, drills[:3])
bring(running.order_line[0], 1, True, 1, drills[1])
bring(running.order_line[1], 10, False, 3)
bring(running.order_line[1], 4, True, 1)
overdue = rent_out("RENT/4", -9, -4, [(bench_seat, 5, 20, 5, 0), (tent, 1, 900, 1, 0)], "return")
bring(overdue.order_line[0], 5, False, 9)
ended = rent_out(
    "RENT/5", -20, -15, [(drill, 1, 127.5, 1, 1), (late_cost, 1, 60, 1, 0)], "returned"
)
ended.order_line[0].write(
    {"pickedup_lot_ids": [(6, 0, drills[3].ids)], "returned_lot_ids": [(6, 0, drills[3].ids)]}
)
bring(ended.order_line[0], 1, False, 20, drills[3])
bring(ended.order_line[0], 1, True, 13, drills[3])
off = rent_out("RENT/6", 8, 9, [(drill, 1, 51, 0, 0)], "cancel")
at(off, state="cancel")
at(off.order_line, state="cancel")
for billed in (running, ended):
    line_of = {"partner_id": bakery.id, "move_type": "out_invoice", "invoice_date": today}
    bills = env["account.move"].create(
        [{**line_of, "invoice_line_ids": [(0, 0, x._prepare_invoice_line(quantity=x.product_uom_qty))
                                          for x in billed.order_line]}]
    )  # fmt: skip
    bills.action_post()
env.cr.commit()
print("CUSTOMER all ok")
