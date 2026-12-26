"""What Enterprise's Approvals had for Purchase into Open Approvals: Purchase
(`pan_approvals_purchase`), after approvals.py.

    approval_category.approval_type                  Create RFQs on the approval type
    approval_product_line.seller_id                  the vendor of that vendor line
    approval_product_line.purchase_order_line_id     the order line that was made for it

An order has its own Deliver To, so a line's warehouse has no place.
"""

env = env(context={**env.context, "active_test": False})
cr = env.cr


def new_ids(model):
    cr.execute(f"SELECT old, new FROM {kept.SCHEMA}.moved WHERE model = %s", (model,))
    return dict(cr.fetchall())


types, lines = new_ids("approval.category"), new_ids("approval.product.line")
DONE = "approval_category.approval_type"  # so that a second run leaves what a person changed since
cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.carried WHERE name = %s LIMIT 1", (DONE,))
if not cr.fetchall() and types:
    kept.carried(DONE, types)
    kinds = [r for r in kept.rows("approval_category") if r["id"] in types]
    makes = [types[r["id"]] for r in kinds if r.get("approval_type") == "purchase"]
    cr.execute("UPDATE pan_approval_type SET creates_order = id = ANY(%s) WHERE id = ANY(%s)",
               (makes, list(types.values())))  # fmt: skip
    if other := sum(r.get("approval_type") not in (None, "purchase") for r in kinds):
        kept.note(f"Approvals: {other} approval types made something else than an order. Here "
                  "they only ask for the approval.")  # fmt: skip
    rows = [r for r in kept.rows("approval_product_line") if r["id"] in lines]
    sellers = kept.alive("product.supplierinfo", {r.get("seller_id") for r in rows})
    vendor = {s.id: s.partner_id.id for s in env["product.supplierinfo"].browse(sellers)}
    orders = kept.alive("purchase.order.line", {r.get("purchase_order_line_id") for r in rows})
    made = env["pan.approval.line"]._fields["purchase_line_ids"]
    for row in rows:
        if row.get("seller_id") in vendor:
            cr.execute("UPDATE pan_approval_line SET vendor_id = %s WHERE id = %s",
                       (vendor[row["seller_id"]], lines[row["id"]]))  # fmt: skip
        if row.get("purchase_order_line_id") in orders:
            cr.execute(
                f'INSERT INTO "{made.relation}" ({made.column1}, {made.column2}) '
                "VALUES (%s, %s) ON CONFLICT DO NOTHING",
                (lines[row["id"]], row["purchase_order_line_id"]),
            )
    if gone := sum(bool(r.get("seller_id")) and r["seller_id"] not in vendor for r in rows):
        kept.note(f"Approvals: {gone} products to approve had a vendor line that is not there any "
                  "more. Choose the vendor at Create RFQ.")  # fmt: skip
    if stores := sum(bool(r.get("warehouse_id")) for r in rows):
        kept.note(f"Approvals: {stores} products to approve named a warehouse. An order has its "
                  "own Deliver To: look at it before you confirm.")  # fmt: skip
    env.invalidate_all()
