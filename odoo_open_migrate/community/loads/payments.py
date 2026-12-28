"""Enterprise Accounting into Open Accounting (`pan_accounting`), part 2: what is around payments.

    account_followup..line       credit.control.policy.level, one policy per company
    level an invoice reached     credit.control.line, as sent, so the next one is the next level
    a customer's follow-up       res.partner: responsible, next action date, manual follow-up
    account_batch_payment        account.payment.order as uploaded, with its payments and file

Not carried, each said in the report when the backup had it: the texts, SMS and activities of
the follow-up levels, and batches that were not sent yet (their payments are there). Budgets are
in budgets.py and report_budgets.py, mandates in direct_debit.py.
"""

from collections import defaultdict
from datetime import timedelta

from odoo import Command, fields

quiet = "tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack no_reset_password"
quiet += " mail_auto_subscribe_no_notify"
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
TODAY = fields.Date.context_today(env.user)


def select(table, where="TRUE", order="id"):
    """Kept rows of a table as large as Community's journal items: only the ones needed."""
    if not kept.has(table):
        return []
    cr.execute(f"SELECT * FROM {kept._from(table)} WHERE {where} ORDER BY {order}")
    names = [c.name for c in cr.description]
    return [dict(zip(names, row, strict=True)) for row in cr.fetchall()]


def todo(table, rows=None):
    """The rows an earlier run did not carry."""
    cr.execute("SELECT id FROM oom_enterprise.carried WHERE name = %s", (table,))
    done = {i for (i,) in cr.fetchall()}
    return [r for r in (kept.rows(table) if rows is None else rows) if r["id"] not in done]


def linked(table, first):
    """A many2many as {id in the column that starts with `first`: [ids of the other]}."""
    names = sorted(c for c in kept.columns(table) if c.endswith("_id"))
    left = next((c for c in names if c.startswith(first)), None)
    right = next((c for c in names if c != left), None)
    return kept.pairs(table, left, right) if left and right else {}


def batches(rows, size=500):
    return (rows[i : i + size] for i in range(0, len(rows), size))


companies = kept.alive("res.company", env["res.company"].search([]).ids)
root = env["res.company"].browse(min(companies))


def company_of(row):
    return row["company_id"] if row.get("company_id") in companies else root.id


# Follow-up ------------------------------------------------------------------------------------


def load_follow_up():
    table = "account_followup_followup_line"
    rows = todo(table, kept.rows(table, "delay, id"))
    levels, count = {}, defaultdict(int)
    template = env.ref("account_credit_control.email_template_credit_control_base")
    policies = {}
    for row in rows:
        company = env["res.company"].browse(company_of(row))
        if company.id not in policies:
            domain = env["account.account"]._check_company_domain(company)
            domain = [*domain, ("account_type", "=", "asset_receivable"), ("non_trade", "=", False)]
            accounts = env["account.account"].with_company(company).search(domain)
            policies[company.id] = env["credit.control.policy"].create({
                "name": "Payment Follow-up", "company_id": company.id,
                "account_ids": [Command.set(accounts.ids)],
            })  # fmt: skip
            company.credit_policy_id = policies[company.id]
        count[company.id] += 1
        letter = row.get("send_letter")
        text = env.ref(f"account_credit_control.3_time_{min(count[company.id], 3)}")
        levels[row["id"]] = env["credit.control.policy.level"].create({
            "name": kept.text(row["name"]) or "/",
            "policy_id": policies[company.id].id,
            "level": count[company.id],
            "computation_mode": "net_days",
            "delay_days": row.get("delay") or 0,
            "channel": "email" if row.get("send_email", True) or not letter else "letter",
            "email_template_id": template.id,
            "custom_text": text.custom_text,
            "custom_mail_text": text.custom_mail_text,
            "mail_show_invoice_detail": True,
        })  # fmt: skip
        kept.translate(levels[row["id"]], "name", row["name"])
    if rows:
        kept.carried(table, list(levels))
        kept.note("Follow-up levels have the standard text of the new app: the old templates were "
                  "written for another screen.")  # fmt: skip
        for name in ("send_sms", "create_activity", "auto_execute"):
            if any(r.get(name) for r in rows):
                kept.note(f"Follow-up levels: the option {name} has no place here.")
    if levels and "followup_line_id" in kept.columns("account_move_line"):
        reached(levels)
    partners()


def reached(levels):
    """An unpaid invoice that had its first reminder gets the second one next."""
    rows = [r for r in select("account_move_line", "followup_line_id IS NOT NULL")
            if r["followup_line_id"] in levels]  # fmt: skip
    for some in batches(rows):
        items = env["account.move.line"].browse(
            kept.alive("account.move.line", [r["id"] for r in some])
        )
        items = items.filtered(
            lambda i: i.parent_state == "posted" and not i.reconciled and i.partner_id
        )
        level = {r["id"]: levels[r["followup_line_id"]] for r in some}
        vals = []
        for item in items:
            due = item.date_maturity or item.date
            sent = min(due + timedelta(days=level[item.id].delay_days), TODAY)
            foreign = item.currency_id != item.company_currency_id
            left = item.amount_residual_currency if foreign else item.amount_residual
            vals.append({
                "date": sent, "date_due": due, "date_sent": sent, "state": "sent",
                "channel": level[item.id].channel, "invoice_id": item.move_id.id,
                "partner_id": item.partner_id.id, "move_line_id": item.id,
                "amount_due": item.amount_currency or item.balance,
                "balance_due": left, "policy_level_id": level[item.id].id,
            })  # fmt: skip
        env["credit.control.line"].create(vals)
        kept.carried("account_move_line", items.ids)


def partners():
    names = ("followup_responsible_id", "followup_next_action_date", "followup_reminder_type")
    have = [n for n in names if n in kept.columns("res_partner")]
    where = " OR ".join(f"{n} IS NOT NULL" for n in have)
    rows = select("res_partner", where) if have else []
    rows += [{"id": i, **row} for i, row in kept.properties("res.partner", names).items()]
    rows = todo("res_partner", rows)
    alive = kept.alive("res.partner", [r["id"] for r in rows])

    def own(value):  # a field per company: {"1": value} since 18.0
        if isinstance(value, dict):
            return value.get(str(root.id)) or next((v for v in value.values() if v), None)
        return value

    users = kept.alive("res.users", {own(r.get(names[0])) for r in rows})
    by_hand = 0
    for row in rows:
        if row["id"] not in alive:
            continue
        vals = {"manual_followup": own(row.get(names[2])) == "manual"}
        if own(row.get(names[0])) in users:
            vals["payment_responsible_id"] = own(row[names[0]])
        if own(row.get(names[1])):
            vals["payment_next_action_date"] = own(row[names[1]])
        if any(vals.values()):
            env["res.partner"].browse(row["id"]).write(vals)
        by_hand += vals["manual_followup"]
    if by_hand:
        kept.note(f"Customers with manual reminders: {by_hand}. A follow-up run passes over them; "
                  "they are under Follow-up, Manual Follow-ups.")  # fmt: skip
    kept.carried("res_partner", list(alive))


# Batch payments -------------------------------------------------------------------------------


def load_batches():
    rows = todo("account_batch_payment")
    draft = sum(r.get("state") == "draft" for r in rows)
    if draft:
        kept.note(f"Batch payments that were not sent yet: {draft} not carried. Their payments are "
                  "there, so a payment order refuses the bills: they would be paid twice. To send "
                  "them, cancel the payment and add the bill to a payment order.")  # fmt: skip
    rows = [r for r in rows if r.get("state") != "draft"]
    journals = kept.alive("account.journal", {r["journal_id"] for r in rows})
    rows = [r for r in rows if r["journal_id"] in journals]
    payments = defaultdict(list)
    if rows and "batch_payment_id" in kept.columns("account_payment"):
        for row in select("account_payment", "batch_payment_id IS NOT NULL"):
            payments[row["batch_payment_id"]].append(row["id"])
    alive = kept.alive("account.payment", {p for some in payments.values() for p in some})
    methods, new, names = {}, {}, set()
    cr.execute("SELECT company_id, name FROM account_payment_order")
    names.update(cr.fetchall())
    for row in rows:
        journal = env["account.journal"].browse(row["journal_id"])
        kind = row.get("batch_type") or "outbound"
        name, company = row.get("name") or f"BATCH/{row['id']}", journal.company_id.id
        if (company, name) in names:  # a name is used once per company here
            name = f"{name} ({row['id']})"
        names.add((company, name))
        order = env["account.payment.order"].create({
            "name": name, "company_id": company, "payment_type": kind,
            "payment_method_line_id": method(journal, kind, methods).id,
            "journal_id": journal.id, "date_prefered": "fixed",
        })  # fmt: skip
        new[row["id"]] = order.id
        some = env["account.payment"].browse([p for p in payments[row["id"]] if p in alive])
        env["account.payment.line"].create([{
            "order_id": order.id, "partner_id": p.partner_id.id, "currency_id": p.currency_id.id,
            "amount_currency": p.amount, "communication": p.memo or p.name, "date": p.date,
            "communication_type": "free", "partner_bank_id": p.partner_bank_id.id,
            "payment_ids": [Command.link(p.id)],
        } for p in some if p.partner_id])  # fmt: skip
        env.flush_all()
        if some:
            cr.execute(
                "UPDATE account_payment SET payment_order_id = %s WHERE id IN %s",
                (order.id, some._ids),
            )
        cr.execute(
            "UPDATE account_payment_order SET state = 'uploaded', date_scheduled = %s, "
            "date_generated = %s, date_uploaded = %s, payment_count = %s WHERE id = %s",
            (
                row.get("date"),
                row.get("export_file_create_date"),
                row.get("date"),
                len(some),
                order.id,
            ),
        )
        cr.execute(
            "UPDATE account_payment_line SET state = 'uploaded' WHERE order_id = %s", (order.id,)
        )
        kept.stamp(order, [row])
    for row in rows:  # the file for the bank: an ordinary attachment of the order from here on
        cr.execute(
            "UPDATE ir_attachment SET res_field = NULL, name = coalesce(%s, name) "
            "WHERE res_model = 'oom:account.batch.payment' AND res_id = %s "
            "AND res_field = 'export_file' RETURNING id",
            (row.get("export_filename"), row["id"]),
        )
        file = cr.fetchone()
        if file:
            cr.execute("UPDATE account_payment_order SET payment_file_id = %s WHERE id = %s",
                       (file[0], new[row["id"]]))  # fmt: skip
    kept.chatter("account.batch.payment", "account.payment.order", new)
    env.invalidate_all()
    kept.carried("account_batch_payment", list(new))
    kept.carried("account_payment", [p for b in new for p in payments[b] if p in alive])


def method(journal, kind, made):
    """Old batches hang on a payment method nobody can choose any more."""
    if (journal.id, kind) not in made:
        manual = env.ref(
            f"account.account_payment_method_manual_{'in' if kind == 'inbound' else 'out'}"
        )
        made[journal.id, kind] = env["account.payment.method.line"].create({
            "name": "Batch Payment (before the move)", "payment_method_id": manual.id,
            "journal_id": journal.id, "company_id": journal.company_id.id, "active": False,
            "bank_account_link": "fixed", "payment_order_ok": True, "selectable": True,
        })  # fmt: skip
        why = "the method of batches from before the move"
        kept.made("account.payment.method.line", made[journal.id, kind].ids, why)
    return made[journal.id, kind]


load_follow_up()
load_batches()
