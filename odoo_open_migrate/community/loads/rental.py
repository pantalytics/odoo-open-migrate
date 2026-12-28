"""Enterprise Rental's periods, prices and settings into Open Rental (`pan_rental`).
rental_orders.py follows with the orders, rental_stock.py with serial numbers and stock moves.

    sale.temporal.recurrence     pan.rental.period; the shipped one when it is the same period
    product.pricing              pan.rental.price: product, variants, pricelist, period, price
    product.template             the same record
      rent_ok                    Rental
      extra_hourly, extra_daily  Late Price per Hour, Late Price per Day
      preparation_time           Preparation Time
    res.company                  the same record
      extra_hour, extra_day      Default Late Price per Hour, per Day
      min_extra_hour             Late Margin
      extra_product              Product for Rental Costs
      padding_time               Default Preparation Time

A price is in the currency of its pricelist, else of the product. One in another currency has no
place: it is in the export and counted, never converted. So is a price for variants that are all
gone, which would be a price for every variant here.
"""

from collections import Counter

DONE = "rental.settings"  # so that a second run leaves what a person changed since
PERIOD, PRICE = "pan.rental.period", "pan.rental.price"
env = env(context={**env.context, "active_test": False, "tracking_disable": True})
cr, count = env.cr, Counter()
NOTES = """
currency|{} rental prices were in another currency than their pricelist or product. They are in the
 export only: set them again.
variants|{} rental prices were for variants that are gone. They are in the export only.
price|{} rental prices had no product, no period we can take over, or were below zero. They are in
 the export only.
other|{} prices per period are of products that are not rented out. They are in the export only.
period|{} rental periods had a length or a time we do not know. They are in the export only.
night|{} rental periods went by the night in another unit than days. Here only days go by the
 night: check their prices.
none|{} products for rent have no rental price. Set one before the next order.
company|{} products had other late prices or another preparation time per company. Here a product
 has one: check them.
product|{} companies had a product for late costs that is gone. A new one is made when it is needed.
"""
TIMES = ("pickup_time", "return_time")
PRODUCT = {
    "extra_hourly": "pan_late_price_hour",
    "extra_daily": "pan_late_price_day",
    "preparation_time": "pan_preparation_hours",
}
COMPANY = {
    "extra_hour": "pan_late_price_hour",
    "extra_day": "pan_late_price_day",
    "min_extra_hour": "pan_late_margin_hours",
    "padding_time": "pan_preparation_hours",
}


def load_companies():
    rows = kept.rows("res_company")
    alive = kept.alive("res.company", {r["id"] for r in rows})
    products = kept.alive("product.product", {r.get("extra_product") for r in rows})
    for row in rows:
        if row["id"] not in alive:
            continue
        values = {new: row[old] for old, new in COMPANY.items() if row.get(old) is not None}
        values = {name: max(value, 0) for name, value in values.items()}
        if row.get("extra_product") in products:
            values["pan_rental_cost_product_id"] = row["extra_product"]
        elif row.get("extra_product"):
            count["product"] += 1
        env["res.company"].browse(row["id"]).write(values)


def load_products():
    """In SQL: nothing else of a product follows from these."""
    rows = kept.rows("product_template")
    per_company = kept.properties("product.template", list(PRODUCT))  # up to 17.0
    company_of = {}
    if rows:
        cr.execute("SELECT id, company_id FROM product_template")
        company_of = dict(cr.fetchall())
    done = []
    for row in rows:
        if row["id"] not in company_of or not {"rent_ok", *PRODUCT} & row.keys():
            continue
        values, several = {}, False
        for old, new in PRODUCT.items():
            value = per_company.get(row["id"], {}).get(old, row.get(old))
            if isinstance(value, dict):  # one per company
                several |= len(set(value.values())) > 1
                main = str(company_of[row["id"]] or env.company.id)
                value = value.get(main, next(iter(value.values()), None))
            if value is not None:
                values[new] = max(value, 0)
        count["company"] += several
        values["pan_rent_ok"] = bool(row.get("rent_ok"))
        names = ", ".join(f'"{name}" = %s' for name in values)
        cr.execute(
            f"UPDATE product_template SET {names} WHERE id = %s", [*values.values(), row["id"]]
        )
        if row.get("rent_ok"):
            done.append(row["id"])
    kept.carried("product_template", done)
    env.invalidate_all()
    return set(done)


def load_periods():
    """{old id: period}. A shipped one that is the same period gets the customer's name for it."""
    shipped = {}
    for period in env[PERIOD].search([]):
        shipped.setdefault(same(period.read(["unit", "duration", "overnight", *TIMES])[0]), period)
    units = dict(env[PERIOD]._fields["unit"].selection)
    out, new = {}, []
    rows = kept.rows("sale_temporal_recurrence")
    for row in rows:
        row["duration"] = 1 if row.get("duration") is None else row["duration"]
        if row.get("overnight"):  # 0 is a fixed price, and a night is always at least one
            row["duration"] = max(row["duration"], 1)
        row.update({name: row.get(name) or 0.0 for name in TIMES})
        if (
            row.get("unit") not in units
            or row["duration"] < 0
            or not all(0 <= row[name] < 24 for name in TIMES)
        ):
            count["period"] += 1
            continue
        count["night"] += bool(row.get("overnight") and row["unit"] != "day")
        period = row.get("active") is not False and shipped.pop(same(row), None)
        if not period:
            new.append(row)
            period = env[PERIOD].create({
                "name": kept.text(row["name"]) or f"{row['duration']} {units[row['unit']]}",
                "unit": row["unit"], "duration": row["duration"],
                "active": row.get("active") is not False, "overnight": bool(row.get("overnight")),
                "pickup_time": row["pickup_time"], "return_time": row["return_time"],
            })  # fmt: skip
        kept.translate(period, "name", row.get("name"))
        out[row["id"]] = period
    kept.stamp(env[PERIOD].union(*(out[r["id"]] for r in new)), new)
    kept.moved("sale.temporal.recurrence", PERIOD, {old: p.id for old, p in out.items()})
    kept.carried("sale_temporal_recurrence", list(out))
    return out


def same(period):
    """What makes two periods the same: the times only count by the night."""
    night = bool(period.get("overnight"))
    times = tuple(round(period[name], 4) for name in TIMES) if night else ()
    return period["unit"], period["duration"], night, times


def load_prices(periods, rented):
    rows = kept.rows("product_pricing")
    only = kept.linked("product.pricing", "product_variant_ids")
    lists = kept.alive("product.pricelist", {r.get("pricelist_id") for r in rows})
    lists = {p.id: p for p in env["product.pricelist"].browse(sorted(lists))}
    cr.execute("SELECT id, product_tmpl_id FROM product_product")
    variants = dict(cr.fetchall())
    good, values = [], []
    for row in rows:
        product, pricelist = row.get("product_template_id"), row.get("pricelist_id")
        if product not in rented:
            count["other" if product else "price"] += 1
            continue
        period, price = periods.get(row.get("recurrence_id")), row.get("price") or 0
        if not period or price < 0 or (pricelist and pricelist not in lists):
            count["price"] += 1
            continue
        had = only.get(row["id"], [])
        mine = [v for v in had if variants.get(v) == product]
        if had and not mine:
            count["variants"] += 1
            continue
        of = lists[pricelist] if pricelist else env["product.template"].browse(product)
        if row.get("currency_id") and row["currency_id"] != of.currency_id.id:
            count["currency"] += 1
            continue
        good.append(row)
        values.append({
            "product_tmpl_id": product, "product_ids": [(6, 0, mine)], "price": price,
            "pricelist_id": pricelist or False, "period_id": period.id,
        })  # fmt: skip
    prices = env[PRICE].create(values)
    kept.stamp(prices, good)
    kept.moved("product.pricing", PRICE, {r["id"]: p.id for r, p in zip(good, prices, strict=True)})
    kept.carried("product_pricing", [r["id"] for r in good])
    count["none"] = len(rented - set(prices.product_tmpl_id.ids))


cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.carried WHERE name = %s", [DONE])
if not cr.fetchall() and "rent_ok" in kept.columns("product_template"):
    load_companies()
    load_prices(load_periods(), load_products())
    kept.carried(DONE, [1])
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(f"Rental: {text.format(count[key])}")
