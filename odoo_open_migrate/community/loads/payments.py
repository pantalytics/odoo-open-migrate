"""Enterprise Accounting into Open Accounting (`pan_accounting`), part 2: what is around payments.

    account_followup..line       credit.control.policy.level, one policy per company
    level an invoice reached     credit.control.line, as sent, so the next one is the next level
    a customer's follow-up       res.partner: responsible, next action date, manual follow-up
    account_batch_payment        account.payment.order as uploaded, with its payments and file
    crossovered_budget (to 17)   the same tables in OCA's account_budget_oca
    budget_analytic (from 18)    crossovered.budget, revenue positive and expenses negative
    account_report_budget        crossovered.budget, one budgetary position per account

Not carried, each said in the report when the backup had it: the texts, SMS and activities of
the follow-up levels, batches that were not sent yet (their payments are there), direct debit
mandates, and which analytic plan a budget line named beside the first.
"""

from collections import defaultdict
from datetime import timedelta

from dateutil.relativedelta import relativedelta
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


# Budgets --------------------------------------------------------------------------------------

STATE = {"draft": "draft", "confirmed": "validate", "revised": "cancel", "canceled": "cancel"}


def post(name, accounts, company):
    """A budgetary position: OCA's name for the accounts a budget line is about."""
    vals = {"name": name, "company_id": company, "account_ids": [Command.set(accounts)]}
    return env["account.budget.post"].with_company(company).create(vals).id


def budget(row, name, start, stop, state, lines):
    users = kept.alive("res.users", {row.get("user_id")})
    new = env["crossovered.budget"].create({
        "name": name or "/", "company_id": company_of(row), "date_from": start, "date_to": stop,
        "state": state, "creating_user_id": next(iter(users), env.uid),
        "crossovered_budget_line_ids": [Command.create(line) for line in lines],
    })  # fmt: skip
    kept.stamp(new, [row])
    return new.id


def load_old_budgets():
    """Up to 17.0: Enterprise and OCA have the same three tables."""
    pairs = linked("account_budget_rel", "budget")
    alive = kept.alive("account.account", {a for some in pairs.values() for a in some})
    posts = {}
    for row in todo("account_budget_post"):
        accounts = [a for a in pairs.get(row["id"], []) if a in alive]
        if accounts:
            posts[row["id"]] = post(kept.text(row["name"]), accounts, company_of(row))
    kept.moved("account.budget.post", "account.budget.post", posts)
    kept.carried("account_budget_post", list(posts))
    rows = todo("crossovered_budget")
    items, lines, left = todo("crossovered_budget_lines"), defaultdict(list), 0
    analytic = kept.alive("account.analytic.account", {r.get("analytic_account_id") for r in items})
    for row in items:
        if row.get("general_budget_id") not in posts:
            left += 1  # OCA wants a position on every line
            continue
        account = row.get("analytic_account_id")
        lines[row["crossovered_budget_id"]].append({
            "general_budget_id": posts[row["general_budget_id"]],
            "analytic_account_id": account if account in analytic else False,
            "date_from": row["date_from"], "date_to": row["date_to"],
            "paid_date": row.get("paid_date"), "planned_amount": row.get("planned_amount") or 0.0,
        })  # fmt: skip
    if left:
        kept.note(f"Budget lines without a budgetary position: {left} not carried.")
    new = {r["id"]: budget(r, kept.text(r["name"]), r["date_from"], r["date_to"], r["state"],
                           lines[r["id"]]) for r in rows}  # fmt: skip
    placed = [r["id"] for r in items if r.get("general_budget_id") in posts]
    kept.carried("crossovered_budget_lines", placed)
    kept.chatter("crossovered.budget", "crossovered.budget", new)
    kept.carried("crossovered_budget", list(new))


def load_analytic_budgets():
    """From 18.0 a budget is about analytic accounts, for revenue or for expenses."""
    rows, items = todo("budget_analytic"), defaultdict(list)
    lines = todo("budget_line")
    plans = ["account_id", *sorted(c for c in kept.columns("budget_line") if c.startswith("x_"))]
    alive = kept.alive("account.analytic.account", {r.get(p) for r in lines for p in plans})
    for row in lines:
        items[row.get("budget_analytic_id")].append(row)
    posts, more, new, both = {}, 0, {}, 0
    for row in rows:
        kind, company = row.get("budget_type") or "expense", company_of(row)
        both += kind == "both"
        if (kind, company) not in posts:
            kinds = {"revenue": ("income",), "expense": ("expense",)}.get(
                kind, ("income", "expense")
            )
            Account = env["account.account"].with_company(company)
            found = Account.search(Account._check_company_domain(company))
            found = found.filtered(lambda a, k=kinds: a.account_type.startswith(k))
            name = {"revenue": "Revenue", "expense": "Expenses"}.get(kind, "Revenue and Expenses")
            posts[kind, company] = post(name, found.ids, company) if found else None
        if not posts[kind, company]:
            continue
        sign, make = -1 if kind == "expense" else 1, []
        for item in items[row["id"]]:
            accounts = [item[p] for p in plans if item.get(p) in alive]
            more += len(accounts) > 1
            make.append({
                "general_budget_id": posts[kind, company],
                "analytic_account_id": accounts[0] if accounts else False,
                "date_from": item.get("date_from") or row["date_from"],
                "date_to": item.get("date_to") or row["date_to"],
                "planned_amount": sign * float(item.get("budget_amount") or 0),
            })  # fmt: skip
        state = STATE.get(row.get("state"), "done" if row.get("state") == "done" else "draft")
        new[row["id"]] = budget(
            row, kept.text(row["name"]), row["date_from"], row["date_to"], state, make
        )
        kept.carried("budget_line", [i["id"] for i in items[row["id"]]])
    if more:
        kept.note(f"Budget lines with more than one analytic account: {more} keep the first.")
    if both:
        kept.note(f"Budgets for revenue and expenses together: {both}. Their amounts are as they "
                  "were; expenses count as negative here, so check the sign.")  # fmt: skip
    kept.chatter("budget.analytic", "crossovered.budget", new)
    kept.carried("budget_analytic", list(new))


def load_report_budgets():
    """Budgets of the financial reports: an amount per account per month. The sign is read from
    the budget itself: here revenue is positive and an expense negative."""
    rows, items = todo("account_report_budget"), defaultdict(list)
    for item in todo("account_report_budget_item"):
        items[item["budget_id"]].append(item)
    alive = kept.alive(
        "account.account", {i["account_id"] for some in items.values() for i in some}
    )
    accounts = env["account.account"].browse(alive)
    kind = {a.id: a.account_type.split("_")[0] for a in accounts}
    new, posts, mixed = {}, {}, 0
    for row in rows:
        company, some = company_of(row), [i for i in items[row["id"]] if i["account_id"] in alive]
        signs, lines = defaultdict(set), []
        for item in some:
            if item.get("amount"):
                signs[kind[item["account_id"]]].add(item["amount"] > 0)
        if not some or any(len(s) > 1 for k, s in signs.items() if k in ("income", "expense")):
            mixed += bool(some)
            continue
        for item in some:
            account = item["account_id"]
            if (company, account) not in posts:
                name = accounts.browse(account).with_company(company).display_name
                posts[company, account] = post(name, [account], company)
            amount = float(item.get("amount") or 0)
            if kind[account] in ("income", "expense"):
                amount = abs(amount) if kind[account] == "income" else -abs(amount)
            start = item["date"].replace(day=1)
            lines.append({
                "general_budget_id": posts[company, account], "date_from": start,
                "date_to": start + relativedelta(months=1, days=-1), "planned_amount": amount,
            })  # fmt: skip
        dates = [d for line in lines for d in (line["date_from"], line["date_to"])]
        new[row["id"]] = budget(row, kept.text(row["name"]), min(dates), max(dates), "draft", lines)
        kept.carried("account_report_budget_item", [i["id"] for i in some])
    if mixed:
        kept.note(f"Budgets of the reports with amounts of both signs for one kind of account: "
                  f"{mixed} not carried, because the sign says nothing sure.")  # fmt: skip
    kept.carried("account_report_budget", list(new))


load_follow_up()
load_batches()
load_old_budgets()
load_analytic_budgets()
load_report_budgets()
if kept.rows("sdd_mandate"):
    kept.note(f"Direct debit mandates: {len(kept.rows('sdd_mandate'))} not carried.")
