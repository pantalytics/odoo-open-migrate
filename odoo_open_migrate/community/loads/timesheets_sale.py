"""Which hours were invoiced, into Open Timesheets (`pan_timesheets_sale`), after timesheets.py.

The option to invoice approved hours only was a setting of the whole database
(`sale.invoiced_timesheet`); here it is one of a company. An order item keeps what it says is
delivered, invoiced and to invoice: nothing is worked out again now. What Open Timesheets would
make of it at the next change is looked up, and the items where that is another number are counted.
"""

env = env(context={**env.context, "active_test": False, "tracking_disable": True}, su=True)
cr = env.cr
cr.execute("SELECT value FROM ir_config_parameter WHERE key = 'sale.invoiced_timesheet'")
only = cr.fetchone() == ("approved",)
cr.execute("SELECT count(*) FROM res_company WHERE pan_invoice_approved")
if only and not cr.fetchone()[0]:
    env.flush_all()
    cr.execute("UPDATE res_company SET pan_invoice_approved = true")
    env.invalidate_all()
    kept.note("Timesheets: only approved hours are invoiced, as before. It is a setting of each "
              "company now.")  # fmt: skip
    items = env["sale.order.line"].search(
        [("qty_delivered_method", "=", "timesheet"), ("state", "=", "sale")]
    )
    other = 0
    for at in range(0, len(items), 1000):
        some = items[at : at + 1000]
        was, now = {i.id: i.qty_delivered for i in some}, some._prepare_qty_delivered()
        other += sum(abs(was[i.id] - now.get(i, 0)) > 0.005 for i in some)
        env.invalidate_all()
    if other:
        kept.note(f"Timesheets: {other} order items have another number of delivered hours when "
                  "only approved hours count. They keep the number they had until their hours "
                  "change: compare Delivered with the hours of the item.")  # fmt: skip
