# What rental.sql has to look like in Open Rental, and that its rentals go on.
from datetime import timedelta

env = env(context={**env.context, "active_test": False})
cr = env.cr


def rows(sql):
    cr.execute(sql)
    return cr.fetchall()


def new(model):
    return dict(rows(f"SELECT old, new FROM oom_enterprise.moved WHERE model = '{model}'"))


# ---- settings
company, branch = env["res.company"].browse((1, 9002))
late = ("pan_late_price_day", "pan_late_price_hour", "pan_late_margin_hours")
assert [company[f] for f in late] == [40, 5, 2] and company.pan_preparation_hours == 3
assert company.pan_rental_cost_product_id.id == 9504
assert [branch[f] for f in late] == [0, 7, 1] and not branch.pan_rental_cost_product_id
product = env["product.template"].browse
of = ("pan_rent_ok", "pan_late_price_day", "pan_late_price_hour", "pan_preparation_hours")
assert [product(9501)[f] for f in of] == [True, 30, 4, 1.5]
assert [product(9502)[f] for f in of] == [True, 0, 2, 0]
assert not product(9503).pan_rent_ok and product(9507).pan_rent_ok

# ---- periods
period = {
    old: env["pan.rental.period"].browse(i) for old, i in new("sale.temporal.recurrence").items()
}
assert set(period) == {1, 2, 3, 4, 6, 7}
assert period[1] == env.ref("pan_rental.period_day") and period[1].name == "Daily"
assert period[2] != period[1] and period[2].name == "A day too"
assert (period[7].duration, period[7].name) == (0, "Whole rental")
assert period[3] != env.ref("pan_rental.period_night")
assert (period[3].overnight, period[3].pickup_time, period[3].return_time) == (True, 15, 11)
assert (period[4].unit, period[4].active, period[4].create_date.year) == ("year", False, 2024)

# ---- prices
price = {old: env["pan.rental.price"].browse(i) for old, i in new("product.pricing").items()}
assert set(price) == {1, 2, 3, 6, 7, 10, 12}, sorted(price)
assert (price[1].price, price[1].period_id, price[1].pricelist_id.id) == (25.5, period[1], False)
assert (price[2].pricelist_id.id, price[2].period_id) == (9701, period[3])
assert price[3].currency_id != company.currency_id and price[3].price == 99
assert not price[6].product_ids and price[7].product_ids.ids == [9515]

# ---- orders: nothing of a sales order changed
same = "SELECT count(*) FROM {0} b JOIN {1} t ON t.id = b.id WHERE ({2}) IS DISTINCT FROM ({3})"
for before, table, names in (
    ("before_orders", "sale_order", "amount_untaxed amount_total state invoice_status write_date"),
    ("before_lines", "sale_order_line",
     "price_unit technical_price_unit price_subtotal product_uom_qty qty_delivered qty_invoiced name"),
):  # fmt: skip
    b, t = (", ".join(f"{x}.{n}" for n in names.split()) for x in "bt")
    assert rows(same.format(before, table, b, t)) == [(0,)], before
order = {i: env["sale.order"].browse(9600 + i) for i in range(1, 15)}
line = {i: env["sale.order.line"].browse(9800 + i) for i in range(1, 21)}
status = {i: o.pan_rental_status for i, o in order.items() if o.pan_is_rental}
assert status == {
    1: "draft", 2: "pickup", 3: "pickup", 4: "return", 5: "returned", 6: "returned", 7: "cancel",
    10: "cancel", 11: "return", 12: "returned", 14: "pickup",
}, status  # fmt: skip
assert line[3].pan_has_pickup and line[1].pan_has_pickup, "goods are picked up"
shift = {n: env["pan.planning.shift"].browse(9000 + n) for n in (0, 1)}
assert shift[0].pan_rental_stop == line[3].order_id.pan_rental_stop and shift[0].pan_rental_start
assert not shift[1].pan_rental_start, "not of the rental: a planner made it for another day"
assert not order[8].pan_rental_start and not line[14].pan_is_rental
assert order[4].pan_is_late and not order[2].pan_is_late
assert order[4].pan_next_action_date == order[4].pan_rental_stop == line[7].pan_rental_stop
assert [i for i, x in line.items() if x.pan_is_rental] == [
    1,
    3,
    4,
    5,
    7,
    8,
    10,
    11,
    13,
    16,
    17,
    18,
    20,
]
count = {
    i: (x.qty_delivered, x.pan_qty_returned, x.pan_qty_out)
    for i, x in line.items()
    if x.pan_is_rental
}
assert count[4] == (2, 1, 1) and count[5] == (1, 0.5, 0.5) and count[11] == (4, 4, 0)
assert count[16] == (1, 0, 1) and count[18] == (1, 1, 0) and count[3] == (0, 0, 0)
assert [(h.kind, h.quantity) for h in line[5].pan_handover_ids.sorted("kind")] == [
    ("pickup", 12),
    ("return", 6),
]
every = env["pan.rental.handover"].search([])
now = env.cr.now()
assert not every.user_id and all(h.date <= now for h in every)
assert line[7].pan_handover_ids.date == order[4].pan_rental_start
assert abs(line[17].pan_handover_ids.date - now) < timedelta(hours=1)
assert (line[9].pan_cost_kind, line[9].pan_cost_of_id) == ("late", line[8])
assert not line[12].pan_cost_kind and not line[12].pan_cost_of_id
# What was written in SQL is what the app makes of it itself.
line_fields = ("qty_delivered", "pan_qty_returned", "pan_qty_out", "qty_delivered_method")
before = {x: [x[f] for f in line_fields] for x in line.values()}
rented = env["sale.order.line"].union(*(x for x in line.values() if x.pan_is_rental))
for name in line_fields:
    env.add_to_compute(rented._fields[name], rented)
env.flush_all()
assert before == {x: [x[f] for f in line_fields] for x in line.values()}
assert not env["mail.message"].search_count([("model", "=", "sale.order")])
notes = rows("SELECT count(*) FROM mail_mail")
assert notes == [(0,)]

# ---- a rental goes on: late, with costs, the rest out, back, undone and longer
total = order[4].amount_total
order[4]._pan_hand_over("return", [(line[7], 1, {})])
assert order[4].pan_rental_status == "returned"
cost = line[7].pan_cost_ids
assert cost.pan_cost_kind == "late" and cost.product_id.id == 9504
assert 60 <= cost.price_unit <= 90, cost.price_unit  # two days of 30, and the hours since
order[3]._pan_hand_over("pickup", [(line[4], 1, {}), (line[5], 12, {})])
assert order[3].pan_rental_status == "return"
order[3]._pan_hand_over("return", [(line[4], 2, {}), (line[5], 18, {})])
assert order[3].pan_rental_status == "returned" and line[4].price_unit == 41.15
order[2].pan_rental_stop += timedelta(days=1)
assert line[3].price_unit == 76.5  # not invoiced yet: three days of 25.50
line[17].pan_handover_ids.action_undo()
assert order[11].pan_rental_status == "pickup"
line[8].pan_handover_ids.filtered(lambda h: h.kind == "return").action_undo()
assert order[5].pan_rental_status == "return"
order[1].action_confirm()
assert order[1].pan_rental_status == "pickup"
# As the note on a cancelled one says.
order[10].action_draft()
order[10].action_confirm()
order[10]._pan_hand_over("return", [(line[16], 1, {})])
assert order[10].pan_rental_status == "returned"
invoice = order[4]._create_invoices()
assert set(invoice.invoice_line_ids.product_id.ids) == {9501, 9504}
env.flush_all()
cr.rollback()
