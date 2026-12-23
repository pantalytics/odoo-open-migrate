"""Quality check 4: the stock, in quantity and in value, ref against work.

19.0 has no stock.valuation.layer: a move holds its value itself, positive, and
goods that leave count negative by `is_out` (stock_account's own reports read it
so). Three things are compared:

- the quantity per product and location;
- the value the moves brought in or took out, per company and product;
- the cost price per product and company, which 19.0 multiplies with the quantity
  for the standard and average methods.

The value of FIFO receipts may differ by a manual revaluation, which 19.0 can only
hold on the receipt itself (deviations/stock_value_19.sql). For those products the
value on hand is compared instead, as 19.0 counts it.
"""

LAYERS = "stock.valuation.layer"

QUANTITIES = (
    "SELECT product_id, location_id, round(sum(quantity), 4)::text AS qty "
    "FROM stock_quant GROUP BY 1, 2 HAVING round(sum(quantity), 4) <> 0"
)
LAYER_VALUES = (
    "SELECT company_id, product_id, round(sum(value), 2)::text AS value "
    "FROM stock_valuation_layer GROUP BY 1, 2"
)
# The same moves on both sides: a layer without a move is a revaluation, compared as cost price.
_MOVED = (
    "SELECT company_id, product_id, round(sum(value), 2) AS value FROM ({rows}) v "
    "GROUP BY 1, 2 HAVING round(sum(value), 2) <> 0"
)
MOVED_BEFORE = _MOVED.format(
    rows="SELECT company_id, product_id, value FROM stock_valuation_layer "
    "WHERE stock_move_id IS NOT NULL"
)
MOVED_AFTER = _MOVED.format(
    rows="SELECT company_id, product_id, CASE WHEN is_in THEN value ELSE -value END AS value "
    "FROM stock_move WHERE state = 'done' AND (is_in OR is_out)"
)
# What is left of each receipt, by its share of the receipt's value.
LEFT_BEFORE = (
    "SELECT company_id, product_id, round(sum(remaining_value), 2) AS value "
    "FROM stock_valuation_layer WHERE stock_move_id IS NOT NULL AND remaining_qty > 0 "
    "GROUP BY 1, 2"
)
LEFT_AFTER = (
    "SELECT m.company_id, m.product_id, round(sum(m.value * l.left_qty / l.quantity), 2) AS value "
    "FROM stock_move m JOIN (SELECT stock_move_id, sum(quantity) AS quantity, "
    "sum(remaining_qty) AS left_qty FROM stock_valuation_layer GROUP BY 1) l "
    "ON l.stock_move_id = m.id WHERE m.is_in AND l.left_qty > 0 AND l.quantity > 0 GROUP BY 1, 2"
)
PRICES = (
    "SELECT p.id AS product_id, c.key AS company_id, round(c.value::numeric, 4)::text AS price "
    "FROM product_product p, jsonb_each_text(p.standard_price) c WHERE c.value::numeric <> 0"
)
# Before 18.0 the same price is in ir_property. One without a company counts for every
# company that has none of its own.
PROPERTY_PRICES = (
    "SELECT DISTINCT ON (1, 2) split_part(p.res_id, ',', 2)::int AS product_id, "
    "c.id::text AS company_id, round(p.value_float::numeric, 4)::text AS price "
    "FROM ir_property p JOIN ir_model_fields f ON f.id = p.fields_id "
    "JOIN res_company c ON p.company_id IS NULL OR p.company_id = c.id "
    "WHERE f.model = 'product.product' AND f.name = 'standard_price' "
    "AND p.res_id LIKE 'product.product,%' ORDER BY 1, 2, p.company_id NULLS LAST"
)
KEY = ("company_id", "product_id")
CENT = 0.011


def stock(cmp) -> dict:
    result = cmp._same(
        4, "Stock", ("stock.quant",), QUANTITIES, ("product_id", "location_id"), "quantities"
    )
    if not cmp.present("stock.quant") or LAYERS not in cmp.models("ref"):
        return result
    if cmp.present(LAYERS):
        value = cmp._same(4, "Stock", (LAYERS,), LAYER_VALUES, KEY, "product values")
        ok, detail = value["ok"], value["detail"]
    else:
        ok, detail = _value_on_moves(cmp)
    result["ok"] = result["ok"] and ok
    result["detail"] += f"; value: {detail}"
    return result


def _value_on_moves(cmp) -> tuple[bool, str]:
    if "stock_valuation_layer" not in cmp.tables("work"):  # OpenUpgrade leaves the old table
        return False, "stock_valuation_layer is gone from the target, so it cannot be compared"
    before = _values(cmp, "ref", MOVED_BEFORE)
    differ = _differ(before, _values(cmp, "work", MOVED_AFTER))
    if differ:
        left = set(_differ(_values(cmp, "ref", LEFT_BEFORE), _values(cmp, "work", LEFT_AFTER)))
        revalued = set(_revalued(cmp))
        differ = [k for k in differ if k not in revalued or k in left]
    detail = f"{len(before)} product values compared"
    if differ:
        detail += f"; {len(differ)} differ (company_id/product_id): {_few(differ)}"
    in_property = "ir.property" in cmp.models("ref")
    old = _values(cmp, "ref", PROPERTY_PRICES if in_property else PRICES, "price")
    new = _values(cmp, "work", PRICES, "price")
    prices = sorted(k for k in old if abs(old[k] - new.get(k, 0)) > 0.0001)
    if prices:
        detail += f"; {len(prices)} cost prices differ (company_id/product_id): {_few(prices)}"
    return not differ and not prices, detail


def _values(cmp, db: str, sql: str, column: str = "value") -> dict[tuple, float]:
    return {(r["company_id"], r["product_id"]): float(r[column] or 0) for r in cmp.q(db, sql)}


def _differ(before: dict, after: dict) -> list[tuple]:
    keys = before.keys() | after.keys()
    return sorted(k for k in keys if abs(before.get(k, 0) - after.get(k, 0)) > CENT)


def _revalued(cmp) -> list[tuple]:
    """Products whose receipts are not worth in 18.0 what they came in for: a revaluation."""
    sql = (
        "SELECT company_id, product_id FROM (SELECT company_id, product_id, stock_move_id, "
        "sum(quantity) AS quantity, sum(value) AS value, sum(remaining_qty) AS left_qty, "
        "sum(remaining_value) AS left_value FROM stock_valuation_layer "
        "WHERE stock_move_id IS NOT NULL GROUP BY 1, 2, 3) l "
        "WHERE quantity > 0 AND left_qty > 0 "
        "AND abs(left_value - value * left_qty / quantity) >= 0.01 GROUP BY 1, 2"
    )
    return [(r["company_id"], r["product_id"]) for r in cmp.q("ref", sql)]


def _few(keys: list[tuple], show: int = 8) -> str:
    more = f" and {len(keys) - show} more" if len(keys) > show else ""
    return ", ".join("/".join(str(x) for x in k) for k in keys[:show]) + more
