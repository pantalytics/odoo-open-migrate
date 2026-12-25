"""Subscriptions (Enterprise `sale_subscription`) to OCA's `contract` with `product_contract`.

Needs product_contract and contract_sale on 19.0 (OCA/contract; they bring contract,
contract_line_successor and contract_termination). Why not `subscription_oca` from the same
repository: it has no memory of the period last invoiced and takes payment terms from the
customer; moving a subscription to In Progress sets its start and next invoice date to today, and
an end date in the past can cost a period or add one. `contract` is marked Production/Stable,
keeps the last day invoiced per line and stops at the end date by itself.

In Enterprise a subscription is a sales order with extra columns. The order stays what it was in
Community; beside it comes a contract that invoices from the next period on.

    sale_order (is_subscription)         contract.contract: customer, invoice address, currency,
                                         payment terms, fiscal position, journal, salesperson,
                                         customer reference
    sale_order_line, recurring product   contract.line: quantity, unit, price, discount, analytic,
                                         start and end date, last day invoiced, next invoice date
    in progress / paused / closed        running lines / canceled lines and the tag Paused /
                                         a terminated contract with its reason and date
    renewed orders and confirmed upsells ended lines on the contract that followed them
    their invoices                       account_move_line.contract_line_id
    sale_subscription_plan               a contract tag, and the recurrence of lines and products
    product_template.recurring_invoice   is_contract: no longer invoiced from the sales order
    sale_order_close_reason              contract.terminate.reason
    open quotations with a plan          their lines get the plan's recurrence; a renewal that
                                         replaces every line of its contract is linked to it

Nothing is invoiced by the load, and nothing twice after it: the recurring lines cannot be
invoiced from the sales order any more, the scheduled action that makes invoices from contracts is
off until somebody turns it on, and what it then makes is a draft. A subscription whose next period
is not certain (no next invoice date, or a draft invoice still open) gets canceled lines and the
tag "Check after the move" instead of a guess.

Not carried: prices per plan, saved payment tokens and automatic payment, the revenue history
(MRR log), what a customer may do in the portal (close, renew, add), quotation templates' plans.
17.0 and up have these columns; 16.0 had stages and `sale_temporal_recurrence`.
"""

from collections import Counter, defaultdict
from datetime import timedelta

from odoo import fields

BATCH = 500
CHECK, PAUSED = "Check after the move", "Paused"
RULE = {"day": "daily", "week": "weekly", "month": "monthly", "year": "yearly"}
RUNNING, STOPPED = ("3_progress", "4_paused"), "6_churn"
CTX = "mail_create_nosubscribe mail_create_nolog mail_notrack tracking_disable no_reset_password"
CTX += " mail_auto_subscribe_no_notify skip_modification_mail"
CTX = {**dict.fromkeys(CTX.split(), True), "active_test": False}


def fetch(query, *params):
    env.cr.execute(query, params)
    names = [c.name for c in env.cr.description]
    return [dict(zip(names, row, strict=True)) for row in env.cr.fetchall()]


def read_plans():
    """{plan id: (rule, interval, name)}; rule None when Community has no such period."""
    plans = {}
    for row in kept.rows("sale_subscription_plan"):
        every = row["billing_period_value"] or 1
        plans[row["id"]] = (RULE.get(row["billing_period_unit"]), every, kept.text(row["name"]))
    if not plans:  # 16.0
        for row in kept.rows("sale_temporal_recurrence"):
            plans[row["id"]] = (RULE.get(row["unit"]), row["duration"] or 1, kept.text(row["name"]))
    return plans


def read_subscriptions():
    """The kept columns of every order that has to do with a subscription, with `state` and
    `plan` the same whatever version they come from."""
    stages = {r["id"]: r.get("category") for r in kept.rows("sale_order_stage")}
    by_stage = {"draft": "1_draft", "progress": "3_progress", "paused": "4_paused"}
    rows = {}
    for row in kept.rows("sale_order"):
        row["plan"] = row.get("plan_id") or row.get("recurrence_id")
        state = row.get("subscription_state")
        if not state and row.get("is_subscription"):
            state = by_stage.get(stages.get(row.get("stage_id")), "3_progress")
            state = STOPPED if stages.get(row.get("stage_id")) == "closed" else state
            if state == "1_draft" and row.get("subscription_management") == "renew":
                state = "2_renewal"
        if not state and row.get("subscription_management") == "upsell":
            state = "7_upsell"
        row["sub"] = state
        if state or row["plan"]:
            rows[row["id"]] = row
    if stages:  # 16.0 closes a renewed order: it is renewed when a running one points at it
        for row in rows.values():
            parent = rows.get(row.get("subscription_id"))
            if parent and parent["sub"] == STOPPED and row["sub"] in (*RUNNING, STOPPED):
                parent["sub"] = "5_renewed"
    return rows


def dates(row, order, rule, interval):
    """(start, end, last day invoiced, next invoice date, why it needs a look or None)."""
    day = timedelta(days=1)
    start = row.get("start_date") or order["date_order"].date()
    following, end = row.get("next_invoice_date"), row.get("end_date")
    if row["sub"] == STOPPED:
        end = end or left.get(row["id"]) or (following and following - day)
        end = max(end or order["write_date"].date(), start)
        return start, end, end, None, None
    end = end and max(end, start)
    why = None
    if not rule:
        why = "its plan has a period Community does not know"
    elif not following:
        if order["id"] in invoiced:
            why = "it had no next invoice date"
        following = start
    elif following <= start and order["id"] in invoiced:
        why = "it was invoiced, but its next invoice date was still the start date"
    if order["id"] in drafts:
        why = "it has an invoice in draft: post or delete that one first"
    if end and following >= end:
        return start, end, end, None, None  # invoiced up to its end
    start = min(start, following)
    return start, end, following - day if following > start else None, following, why


plans = read_plans()
subs = read_subscriptions()
LOADED = """SELECT DISTINCT l.order_id FROM contract_line c
    JOIN sale_order_line l ON l.id = c.sale_order_line_id"""
there = {row["order_id"] for row in fetch(LOADED)}
ORDERS = """SELECT id, name, state, date_order, create_date, write_date, create_uid, write_uid,
    partner_id, partner_invoice_id, company_id, currency_id, user_id, payment_term_id,
    fiscal_position_id, journal_id, client_order_ref FROM sale_order WHERE id = ANY(%s)"""
orders = {o["id"]: o for o in fetch(ORDERS, list(subs))}
recurring = {r["id"] for r in kept.rows("product_template") if r.get("recurring_invoice")}
lines = defaultdict(list)
for line in fetch(
    "SELECT l.id, l.order_id, l.product_id, l.product_uom_id, l.name, l.product_uom_qty, "
    "l.price_unit, l.discount, l.analytic_distribution, l.sequence, "
    "t.invoice_policy FROM sale_order_line l JOIN product_product p ON p.id = l.product_id "
    "JOIN product_template t ON t.id = p.product_tmpl_id WHERE l.order_id = ANY(%s) "
    "AND l.display_type IS NULL AND NOT coalesce(l.is_downpayment, false) "
    "AND t.id = ANY(%s) AND l.product_uom_qty != 0 ORDER BY l.order_id, l.sequence, l.id",
    list(subs),
    list(recurring),
):
    lines[line["order_id"]].append(line)
billed = fetch(
    "SELECT DISTINCT l.order_id, m.state FROM sale_order_line_invoice_rel r "
    "JOIN sale_order_line l ON l.id = r.order_line_id "
    "JOIN account_move_line a ON a.id = r.invoice_line_id JOIN account_move m ON m.id = a.move_id "
    "WHERE m.move_type = 'out_invoice' AND l.id = ANY(%s)",
    [line["id"] for some in lines.values() for line in some],
)
drafts = {b["order_id"] for b in billed if b["state"] == "draft"}
invoiced = {b["order_id"] for b in billed if b["state"] == "posted"}
left = {
    r["order_id"]: r.get("effective_date") or r["event_date"]
    for r in kept.rows("sale_order_log", order="event_date, id")
    if r.get("event_type") == "2_churn"
}


def chain(order_id):
    return subs[order_id].get("origin_order_id") or order_id


confirmed = [i for i in sorted(orders) if orders[i]["state"] in ("sale", "done")]
history, new, empty = defaultdict(list), [], 0
current = {}  # {first order of the chain: the order whose contract goes on}
for i in confirmed:
    if subs[i]["sub"] in (*RUNNING, STOPPED) and lines.get(i):
        if subs[i]["sub"] in RUNNING or chain(i) not in current:
            current[chain(i)] = i
        if i not in there:
            new.append(i)
    elif subs[i]["sub"] in (*RUNNING, STOPPED) and i not in there:
        empty += 1
alone = 0
for i in confirmed:
    if subs[i]["sub"] in ("5_renewed", "7_upsell") and lines.get(i) and i not in there:
        if current.get(chain(i)) in new:
            history[current[chain(i)]].append(i)
        else:
            alone += 1

tags, reasons = {}, {}


def tag(name):
    if name not in tags:
        Tag = env["contract.tag"]
        tags[name] = Tag.search([("name", "=", name), ("company_id", "=", False)], limit=1)
        tags[name] = tags[name] or Tag.create({"name": name, "company_id": False})
    return tags[name].id


Reason = env["contract.terminate.reason"]
for row in kept.rows("sale_order_close_reason") if new else []:
    name = kept.text(row["name"])
    found = Reason.search([("name", "=", name)], limit=1)
    reasons[row["id"]] = (
        found or Reason.create({"name": name, "terminate_comment_required": False})
    ).id
    kept.carried("sale_order_close_reason", [row["id"]])

Line = env["sale.order.line"]
rel = Line._fields["tax_ids"]
taxes = defaultdict(set)
for r in fetch(
    f"SELECT {rel.column1} AS line, {rel.column2} AS tax FROM {rel.relation} "
    f"WHERE {rel.column1} = ANY(%s)",
    [line["id"] for i in new for line in lines[i]],
):
    taxes[r["line"]].add(r["tax"])
positions, expected = {}, {}


def contract_taxes(order, product_id):
    """The taxes an invoice from the contract gets: the product's, by fiscal position."""
    company = env["res.company"].browse(order["company_id"])
    position = env["account.fiscal.position"].browse(order["fiscal_position_id"] or [])
    if not position:
        key = (order["partner_invoice_id"], company.id)
        if key not in positions:
            partner = env["res.partner"].browse(key[0])
            positions[key] = position.with_company(company)._get_fiscal_position(partner)
        position = positions[key]
    key = (product_id, position.id, company.id)
    if key not in expected:
        product = env["product.product"].browse(product_id)
        own = product.taxes_id.filtered_domain(env["account.tax"]._check_company_domain(company))
        expected[key] = set(position.map_tax(own).ids if position else own.ids)
    return expected[key]


def line_values(line, rule, interval, start, end, last, following, canceled):
    return {
        "sale_order_line_id": line["id"],
        "product_id": line["product_id"],
        "uom_id": line["product_uom_id"],
        # the period on the invoice line, as Enterprise printed it
        "name": f"{line['name']}\n#START# - #END#",
        "sequence": line["sequence"],
        "quantity": line["product_uom_qty"],
        "specific_price": line["price_unit"],
        "automatic_price": False,
        "discount": line["discount"] or 0.0,
        "analytic_distribution": line["analytic_distribution"] or False,
        "recurring_rule_type": rule or "monthly",
        "recurring_interval": interval,
        "recurring_invoicing_type": "pre-paid",
        "date_start": start,
        "date_end": end or False,
        "last_date_invoiced": last or False,
        "recurring_next_date": following or False,
        "is_auto_renew": False,
        "is_canceled": canceled,
    }


def contract_values(i):
    row, order = subs[i], orders[i]
    rule, interval, plan = plans.get(row["plan"], (None, 1, ""))
    start, end, last, following, why = dates(row, order, rule, interval)
    rule, stopped = rule or "monthly", row["sub"] == STOPPED
    look = [f"On hold: {why}."] if why else []
    count["hold"] += bool(why)
    if any(contract_taxes(order, x["product_id"]) != taxes[x["id"]] for x in lines[i]):
        count["taxes"] += not stopped
        look += [] if stopped else ["The sales order had other taxes than the product gives."]
    if any(x["invoice_policy"] == "delivery" for x in lines[i]) and not stopped:
        count["delivered"] += 1
        look.append("A product here was invoiced on delivered quantities, a contract on ordered.")
    if following and end:
        edge, periods = following, 0
        while edge <= end:
            periods += interval
            edge = following + env["contract.line"].get_relative_delta(rule, periods)
        count["part"] += edge - timedelta(days=1) != end
    canceled = row["sub"] == "4_paused" or bool(why)
    commands = [
        (0, 0, line_values(x, rule, interval, start, end, last, following, canceled))
        for x in lines[i]
    ]
    for old in history[i]:
        before = subs[old]
        begin = before.get("start_date") or orders[old]["date_order"].date()
        ended = start - timedelta(days=1) if before["sub"] == "5_renewed" else last
        till = max(before.get("end_date") or ended or begin, begin)
        past, every, _name = plans.get(before["plan"], (None, 1, ""))
        commands += [
            (0, 0, line_values(x, past, every, begin, till, till, None, False)) for x in lines[old]
        ]
    names = [n for n in (plan, row["sub"] == "4_paused" and PAUSED, look and CHECK) if n]
    values = {
        "name": order["name"],
        "code": order["client_order_ref"] or False,
        "date": order["date_order"].date(),
        "partner_id": order["partner_id"],
        "invoice_partner_id": order["partner_invoice_id"] or order["partner_id"],
        "company_id": order["company_id"],
        "manual_currency_id": order["currency_id"],
        "user_id": order["user_id"] or False,
        "payment_term_id": order["payment_term_id"] or False,
        "fiscal_position_id": order["fiscal_position_id"] or False,
        "contract_type": "sale",
        "line_recurrence": True,
        "recurring_rule_type": rule,
        "recurring_interval": interval,
        "date_start": start,
        "last_date_invoiced": last or False,
        "tag_ids": [(6, 0, [tag(n) for n in names])],
        "contract_line_ids": commands,
    }
    if order["journal_id"]:
        values["journal_id"] = order["journal_id"]
    if stopped:
        reason = reasons.get(row.get("close_reason_id"))
        values.update(is_terminated=True, terminate_reason_id=reason, terminate_date=end)
    looks.append(look)
    return values


count, looks = Counter(), []
Contract = env["contract.contract"].with_context(**CTX)
INVOICES = """UPDATE account_move_line a SET contract_line_id = c.id
    FROM sale_order_line_invoice_rel r
    JOIN contract_line c ON c.sale_order_line_id = r.order_line_id
    WHERE a.id = r.invoice_line_id AND a.contract_line_id IS NULL AND c.contract_id = ANY(%s)"""
contracts = {}
for at in range(0, len(new), BATCH):
    part = new[at : at + BATCH]
    looks.clear()
    made = Contract.create([contract_values(i) for i in part])
    for contract, look in zip(made, looks, strict=True):
        if look:  # an internal note: `note` is printed on the contract
            contract._message_log(body=" ".join(look))
    kept.stamp(made, [orders[i] for i in part])
    contracts.update(zip(part, made.ids, strict=True))
    env.cr.execute(INVOICES, (made.ids,))
    env.invalidate_all()
    kept.carried("sale_order", part)
    kept.carried("sale_order", [old for i in part for old in history[i]])


# The product: new quotations with it make a contract, and an order no longer invoices it itself.
def recurrence(plan):
    rule, interval, _name = plans.get(plan, (None, 1, ""))
    return rule or "monthly", interval, "yearly" if rule == "yearly" else "monthly"


used = defaultdict(Counter)
for i, some in lines.items():
    for line in some:
        used[line["product_id"]][subs[i]["plan"]] += 1
Template = env["product.template"].with_context(**CTX)
products = Template.browse(kept.alive("product.template", recurring))
products = products.filtered(lambda p: not p.is_contract)
groups = defaultdict(list)
for product in products:
    seen = sum(
        (used[v] for v in product.with_context(active_test=False).product_variant_ids.ids),
        Counter(),
    )
    seen.pop(None, None)
    count["two plans"] += len(seen) > 1
    groups[recurrence(seen.most_common(1)[0][0] if seen else None)].append(product.id)
for (rule, interval, lasts), ids in groups.items():
    Template.browse(ids).write(
        {
            "is_contract": True,
            "recurring_rule_type": rule,
            "recurring_interval": interval,
            "recurring_invoicing_type": "pre-paid",
            "recurrence_interval": lasts,
            "is_auto_renew": True,  # goes on until somebody stops it, as a subscription did
            "auto_renew_interval": 1,
            "auto_renew_rule_type": lasts,
        }
    )
    kept.carried("product_template", ids)
env.flush_all()

# The sales orders of the new contracts: their recurring lines are the contract's now. In SQL,
# because a write would give the lines of old orders a new description.
OURS = """UPDATE sale_order_line l SET contract_id = c.contract_id, invoice_status = 'no',
    qty_to_invoice = 0, recurring_rule_type = c.recurring_rule_type,
    recurring_interval = c.recurring_interval, recurring_invoicing_type = 'pre-paid',
    recurrence_number = 1, recurrence_interval = 'monthly', is_auto_renew = false,
    contract_start_date_method = 'manual', date_start = c.date_start, date_end = c.date_end
    FROM contract_line c WHERE c.sale_order_line_id = l.id AND c.contract_id = ANY(%s)
    RETURNING l.order_id"""
env.cr.execute(OURS, (list(contracts.values()),))
touched = env["sale.order"].browse({i for (i,) in env.cr.fetchall()})
env.invalidate_all()
env.add_to_compute(touched._fields["invoice_status"], touched)


# Open quotations: confirming one makes a contract with the plan's recurrence and no end date.
def renewed_lines(i):
    """{line of this renewal: the contract line it replaces}, {} unless all are replaced: one the
    renewal leaves out would go on being invoiced beside it."""
    parent = contracts.get(subs[i].get("subscription_id"))
    if subs[i]["sub"] != "2_renewal" or not parent:
        return {}
    ongoing = env["contract.contract"].browse(parent).contract_line_ids
    ongoing = ongoing.filtered(lambda x: x.recurring_next_date and not x.is_canceled)
    left_over, found = list(ongoing), {}
    for line in lines[i]:
        if same := [x for x in left_over if x.product_id.id == line["product_id"]]:
            found[line["id"]] = same[0]
            left_over.remove(same[0])
    return found if len(found) == len(ongoing) else {}


SET_LINE = """UPDATE sale_order_line SET recurring_rule_type = %s, recurring_interval = %s,
    recurrence_interval = %s, recurrence_number = 1, recurring_invoicing_type = 'pre-paid',
    is_auto_renew = false, contract_start_date_method = 'manual', date_start = %s, date_end = %s,
    contract_id = %s, contract_line_id = %s WHERE id = %s"""
quotes = [i for i in sorted(orders) if orders[i]["state"] in ("draft", "sent") and lines.get(i)]
today = fields.Date.today()  # what a new quotation line gets too
for i in quotes if products else []:  # the first run only
    if not subs[i]["plan"]:
        continue
    old = renewed_lines(i)
    one = next(iter(old.values()), None)
    start = one.recurring_next_date if one else subs[i].get("start_date") or today
    count["quotes"] += not one and not subs[i].get("start_date")
    count["linked"] += bool(old)
    count["open"] += subs[i]["sub"] in ("2_renewal", "7_upsell") and not old
    for line in lines[i]:
        replaces = old[line["id"]].id if line["id"] in old else None
        to = (start, subs[i].get("end_date"), one.contract_id.id if one else None, replaces)
        env.cr.execute(SET_LINE, (*recurrence(subs[i]["plan"]), *to, line["id"]))
    kept.carried("sale_order", [i])
env.invalidate_all()

NOTES = f"""
all|{{}} subscriptions are contracts now (Sales, Orders, Contracts). Their scheduled action
 'Generate Recurring Invoices from Contracts' is off, so that nothing is invoiced twice while the
 old Odoo still runs. Turn it on when you stop using the old one. It makes draft invoices; somebody
 confirms and sends them.
hold|{{}} subscriptions are on hold with the tag '{CHECK}': the period to invoice next is not
 certain. The note in the contract's chatter says why; un-cancel the lines when it is clear.
taxes|{{}} running subscriptions had other taxes on the sales order than their products give.
 A contract takes the product's taxes: check them before the first invoice.
delivered|{{}} running subscriptions were invoiced on delivered quantities or hours. A contract
 invoices the quantity that was ordered.
part|{{}} running subscriptions end in the middle of a period. Their last invoice is for the full
 price.
late|{{}} running subscriptions are invoiced on the 29th, 30th or 31st. After a shorter month the
 contract goes on from the last day of that month.
paid|{{}} running subscriptions were paid automatically with a saved card or mandate. Contracts do
 not collect payments: arrange that before the first invoice.
linked|{{}} open renewal quotations are linked to their contract: confirming one replaces the
 contract's lines from the next period on.
open|{{}} open renewal or upsell quotations are not linked to their contract. Confirming one makes
 a second contract, so stop the old lines by hand.
quotes|{{}} open quotations had no start date: it is the day of the move now. Set it before you
 confirm one, the first invoice is for that day.
loose|{{}} order lines for a recurring product were never invoiced, and no contract will do it.
 A sales order no longer invoices those products: invoice them by hand.
two plans|{{}} products were sold with more than one plan. The product has the most used one now;
 choose another on the quotation line.
prices|{{}} prices per plan are not carried over. Check the pricelist rules of recurring products
 before you quote.
first day|{{}} plans invoiced from the first day of the period. Contracts keep their dates; on a
 new quotation set the line's start date yourself.
alone|{{}} renewed or upsold orders have no running subscription after them. They stay ordinary
 sales orders.
empty|{{}} subscriptions had no recurring product left and got no contract.
log|{{}} lines of recurring revenue history are in the export only.
"""

LOOSE = """SELECT count(*) FROM sale_order_line l JOIN sale_order o ON o.id = l.order_id
    JOIN product_product p ON p.id = l.product_id WHERE o.state = 'sale'
    AND l.product_uom_qty > l.qty_invoiced AND p.product_tmpl_id = ANY(%s)
    AND NOT (o.id = ANY(%s))"""
kept.portal_rule("contract.contract", "contract_id", "contract.line", "contract.modification")
if new:
    env.ref("contract.contract_cron_for_invoice").sudo().active = False
    plan_table = "sale_subscription_plan" if kept.has("sale_subscription_plan") else None
    kept.carried(plan_table or "sale_temporal_recurrence", list(plans))
    count["all"] = len(new)
    for i in new:
        if subs[i]["sub"] in RUNNING:
            count["paid"] += bool(subs[i].get("payment_token_id"))
            count["late"] += (subs[i].get("next_invoice_date") or orders[i]["date_order"]).day > 28
    old = [i for i in confirmed if subs[i]["sub"] != "7_upsell"]
    env.cr.execute(LOOSE, (list(recurring), old))
    count["loose"] = env.cr.fetchone()[0]
    count["prices"] = len(kept.rows("sale_subscription_pricing"))
    count["prices"] += sum(1 for r in kept.rows("product_pricelist_item") if r.get("plan_id"))
    count["first day"] = sum(1 for r in kept.rows(plan_table) if r.get("billing_first_day"))
    count["alone"], count["empty"] = alone, empty
    count["log"] = len(kept.rows("sale_order_log"))
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(text.format(count[key]))
