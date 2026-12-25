from datetime import date, timedelta

from dateutil.relativedelta import relativedelta

today, day = date.today(), timedelta(days=1)
Contract, Order = env["contract.contract"], env["sale.order"]
Cron = env.ref("contract.contract_cron_for_invoice")


def m(months):
    return today.replace(day=10) + relativedelta(months=months)


def contract(name):
    found = Contract.search([("name", "=", name)])
    assert len(found) == 1, (name, found)
    return found


def tags(name):
    return set(contract(name).tag_ids.mapped("name"))


def new_invoices(name):
    return contract(name)._get_related_invoices().filtered(lambda x: x.id > 10000).sorted("id")


carried = [f"S{n}" for n in (901, 902, 903, 904, 906, 910, 911, 912, 913, 914)]
assert sorted(Contract.search([]).mapped("name")) == carried  # twice loaded, once there
assert not Cron.active, "nothing invoices by itself"
assert not env["account.move"].search([("id", ">", 10000)]), "the load invoiced"
assert not env["mail.mail"].search([]), "the load sent mail"

run = contract("S901")
line = run.contract_line_ids.filtered(lambda x: x.sale_order_line_id.id == 9011)
assert (line.date_start, line.last_date_invoiced, line.recurring_next_date) == (
    m(-2),
    m(1) - day,
    m(1),
)
assert run.recurring_next_date == m(1) and not run.date_end
assert (line.quantity, line.price_unit, line.discount, line.price_subtotal) == (3, 40, 10, 108)
assert run.invoice_partner_id.id == 902 and run.payment_term_id.name == "15 Days"
assert run.code == "PO 77" and tags("S901") == {"Monthly"}
assert run.create_date.date() == m(-2)
assert run.invoice_count == 2
upsell = run.contract_line_ids - line
assert upsell.sale_order_line_id.id == 9071 and not upsell.recurring_next_date and upsell.date_end

# The sales order: only the set-up day is still its own to invoice.
order = Order.browse(901)
assert order.order_line.filtered("is_contract").qty_to_invoice == 0
assert order.order_line.filtered("is_contract").name == "Support plan, gold", "descriptions stay"
assert Order.browse(904).invoice_status == "no" and order.contract_count == 1
assert Order.browse(902).invoice_status != "to invoice"
for number in (901, 902, 904, 905, 906, 907, 910, 914):
    assert not Order.browse(number).need_contract_creation, number

closed = contract("S904")
assert closed.is_terminated and closed.terminate_date == m(-3) - day == closed.date_end
assert closed.terminate_reason_id.name == "Moved to another supplier"
assert not closed.recurring_next_date
renewed = contract("S906")
assert renewed.recurring_next_date == m(1) and renewed.invoice_count == 1, "the old order's invoice"
now, before = renewed.contract_line_ids.sorted("date_start", reverse=True)
assert (now.recurring_rule_type, now.recurring_interval) == ("monthly", 3)
assert before.date_end == m(1) - day and not before.recurring_next_date
assert tags("S903") == {"Monthly", "Paused"} and contract("S903").contract_line_ids.is_canceled
for name in ("S910", "S911"):
    assert "Check after the move" in tags(name) and contract(name).contract_line_ids.is_canceled
    assert "On hold" in contract(name).message_ids[0].body
assert "Check after the move" in tags("S913") & tags("S914")
assert not contract("S912").contract_line_ids.recurring_next_date

# Somebody turns the scheduled action on. Every day of the coming four months:
for number in range(125):
    Contract.cron_recurring_create_invoice(today + number * day)
span = today + 124 * day


def due(first, months, end=None):
    """The dates a subscription has to be invoiced on, up to the last simulated day."""
    dates, n = [], 0
    while (at := first + relativedelta(months=n)) <= min(span, end or span):
        dates.append(at)
        n += months
    return dates


made = new_invoices("S901")
assert made.mapped("invoice_date") == due(m(1), 1), made.mapped("invoice_date")
assert set(made.mapped("amount_untaxed")) == {108} and set(made.mapped("amount_total")) == {124.2}
assert set(made.mapped("state")) == {"draft"} and made.partner_id.id == 902
assert set(made.mapped("ref")) == {"PO 77"} and made.invoice_payment_term_id.name == "15 Days"
assert made[0].line_ids.sale_line_ids.id == 9011, "still on the sales order"
assert m(2).strftime("%Y") in made[0].invoice_line_ids.name
yearly = new_invoices("S902")
assert yearly.mapped("invoice_date") == [today] and yearly.currency_id.name == "EUR"
assert yearly.amount_untaxed == 241 and contract(
    "S902"
).recurring_next_date == today + relativedelta(years=1)
assert new_invoices("S906").mapped("invoice_date") == due(m(1), 3)
assert new_invoices("S906").mapped("amount_untaxed") == [33] * len(due(m(1), 3))
assert len(new_invoices("S913")) == 2, "stops at its end date"
# Months behind: a period a day until it is up to date, none skipped.
assert len(new_invoices("S914")) == len(due(m(-3), 1))
assert contract("S914").recurring_next_date == due(m(-3), 1)[-1] + relativedelta(months=1)
assert new_invoices("S914").invoice_line_ids.product_uom_id.id == 3
for name in ("S903", "S904", "S910", "S911", "S912"):
    assert not new_invoices(name), name
env.cr.rollback()

# Confirm the renewal: its line replaces the old one from the next period on.
renewal = Order.browse(908)
renewal.action_confirm()
assert not Contract.search([("name", "ilike", "S908")])
old, new = line, run.contract_line_ids.filtered(lambda x: x.sale_order_line_id.id == 9081)
assert old.date_end == m(1) - day and not old.recurring_next_date
assert (new.recurring_next_date, new.date_end, new.price_subtotal) == (m(1), False, 180)
assert renewal.invoice_status == "no"
# Confirm a new quotation: a contract with the plan's recurrence that goes on.
quote = Order.browse(909)
quote.action_confirm()
fresh = quote.order_line.contract_id
assert fresh.contract_line_ids.recurring_rule_type == "yearly" and not fresh.date_end
assert fresh.recurring_next_date == today and quote.invoice_status == "no"
# Un-cancel the paused one, from today.
paused = contract("S903").contract_line_ids
paused.uncancel(today)
Contract.cron_recurring_create_invoice(today)
assert new_invoices("S903").mapped("invoice_date") == [today]
assert paused.recurring_next_date == today + relativedelta(months=1)
env.cr.rollback()
