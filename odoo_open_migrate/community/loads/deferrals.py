"""Enterprise's deferrals into Open Accounting's (`pan_accounting_deferral`).

    deferred_start_date, _end_date   start_date and end_date on the same journal item (OCA's fields)
    the entries of one invoice       stay as they are, posted ones and drafts, and are linked to it.
                                     Both apps take the whole amount out on the day of the invoice
                                     and bring a part back on the last day of each month, so a draft
                                     of Enterprise is the entry the app would have made. Each part
                                     is a pan.deferral.line with that entry
    grouped entries of a month       the cutoff of that month and what brings it back the next day
    an invoice without entries       pan.deferral.line without an entry: the cutoff of the next
                                     month counts it, as Enterprise's report did
    the settings                     those of the company, one set for expenses and revenues

No entry is made, changed or removed. Which line of the invoice a part is of is not in the backup:
it is the line on the same account and, when there are more, the one whose schedule has that amount
on that day. When none has, the part is divided over them by their amounts.
"""

from collections import defaultdict
from datetime import timedelta

from odoo import fields
from odoo.addons.pan_accounting_deferral.schedule import month_end, spread
from odoo.exceptions import ValidationError

quiet = "tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack"
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
TODAY = fields.Date.context_today(env.user)
METHOD = {"day": "day", "month": "month", "full_months": "full_month"}
GENERATE = {"on_validation": "post", "manual": "manual"}
ACCOUNT = {
    "expense": "pan_deferred_expense_account_id",
    "revenue": "pan_deferred_revenue_account_id",
}
DONE = "deferrals.done"
count = defaultdict(int)


def batches(rows, size=5000):
    rows = list(rows)
    return (rows[i : i + size] for i in range(0, len(rows), size))


# Dates on the lines ---------------------------------------------------------------------------


def load_dates():
    if not {"deferred_start_date", "deferred_end_date"} <= kept.columns("account_move_line"):
        return
    source = kept._from("account_move_line")
    good = "k.deferred_start_date <= k.deferred_end_date"
    cr.execute(
        "UPDATE account_move_line l SET start_date = k.deferred_start_date, "
        f"end_date = k.deferred_end_date FROM {source} k WHERE k.id = l.id AND {good} "
        "RETURNING l.id"
    )
    done = [i for (i,) in cr.fetchall()]
    kept.carried("account_move_line", done)
    cr.execute(
        f"SELECT count(*) FROM {source} k JOIN account_move_line l ON l.id = k.id "
        "WHERE (k.deferred_start_date IS NOT NULL OR k.deferred_end_date IS NOT NULL) "
        f"AND ({good}) IS NOT TRUE"
    )
    if odd := cr.fetchone()[0]:
        kept.note(f"Journal items with one deferral date, or the last before the first: {odd}. The "
                  "dates are in the export only.")  # fmt: skip
    env.invalidate_all()


# Settings -------------------------------------------------------------------------------------


def said(row, kind, *names):
    """The first of these columns that is there. 17.0 had some for both kinds together."""
    for name in names:
        for column in (name.format(f"_{kind}"), name.format("")):
            if row.get(column):
                return row[column]
    return None


def settings_of(row, kind):
    return {
        "pan_deferral_journal_id": said(row, kind, "deferred{}_journal_id"),
        "pan_deferral_method": METHOD.get(
            said(row, kind, "deferred{}_amount_computation_method"), "month"
        ),
        "pan_deferral_generate": GENERATE.get(
            said(row, kind, "generate_deferred{}_entries_method"), "post"
        ),
    }


def load_settings():
    """Into the main company: that is where the app looks, for a branch too."""
    rows = {r["id"]: r for r in kept.select("res_company")}
    cr.execute(
        "SELECT DISTINCT l.company_id, a.account_type LIKE 'income%%' FROM account_move_line l "
        "JOIN account_account a ON a.id = l.account_id WHERE l.end_date IS NOT NULL"
    )
    used = defaultdict(set)
    for company, revenue in cr.fetchall():
        root = env["res.company"].browse(company).root_id.id
        used[root].add("revenue" if revenue else "expense")
        if company != root and company in rows:
            kinds = ("expense", "revenue")
            mine = [settings_of(rows[company], kind) for kind in kinds]
            count["branch"] += mine != [settings_of(rows.get(root, {}), kind) for kind in kinds]
    for company in env["res.company"].browse(sorted(rows)).exists():
        row = rows[company.id]
        if company.parent_id:
            continue
        both = {kind: settings_of(row, kind) for kind in ("expense", "revenue")}
        kinds = used.get(company.id) or {"expense"}
        count["both"] += len(kinds) == 2 and both["expense"] != both["revenue"]
        vals = both["expense" if "expense" in kinds else "revenue"]
        for kind in ("expense", "revenue"):
            account = said(row, kind, f"deferred_{kind}_account_id")
            if account:
                vals[ACCOUNT[kind]] = account
        for name, value in vals.items():
            if not value:
                continue
            field = env["res.company"]._fields[name]
            if field.relational and not kept.alive(field.comodel_name, [value]):
                continue
            try:
                with cr.savepoint():
                    company[name] = value
            except ValidationError:
                env.invalidate_all()
                company[name] = False  # not the one the chart proposed either: ask for it
                count["account"] += 1
    kept.carried("res_company", list(rows))


# Entries --------------------------------------------------------------------------------------


def balances(ids):
    """{entry: {account: balance}}"""
    out = defaultdict(dict)
    for some in batches(ids):
        cr.execute(
            "SELECT move_id, account_id, sum(balance) FROM account_move_line "
            "WHERE move_id IN %s GROUP BY move_id, account_id",
            (tuple(some),),
        )
        for move, account, balance in cr.fetchall():
            out[move][account] = balance
    return out


def load_entries():
    """The entries of one invoice as {entry: invoice}. The cutoffs of a month are marked here."""
    origins = defaultdict(set)
    for origin, entries in kept.pairs(
        "account_move_deferred_rel", "original_move_id", "deferred_move_id"
    ).items():
        for entry in entries:
            origins[entry].add(origin)
    known = {}
    for some in batches(set(origins).union(*origins.values())):
        cr.execute(
            "SELECT id, state, date, reversed_entry_id FROM account_move WHERE id IN %s",
            (tuple(some),),
        )
        known |= {i: rest for i, *rest in cr.fetchall()}
    entries = {
        e: {o for o in some if o in known}
        for e, some in origins.items()
        if e in known and known[e][0] != "cancel"
    }
    grouped = cutoffs(entries, known)
    back = set(grouped.values())
    for some in batches(grouped):
        cr.execute("UPDATE account_move SET pan_deferral_cutoff = true WHERE id IN %s",
                   (tuple(some),))  # fmt: skip
    links = [(b, c) for c, b in grouped.items() if b]
    single = {}
    for entry, some in entries.items():
        if entry not in grouped and entry not in back and len(some) == 1:
            single[entry] = next(iter(some))
    links += single.items()
    for some in batches(links):
        entry, origin = zip(*some, strict=True)
        cr.execute(
            "UPDATE account_move m SET pan_deferral_origin_id = v.origin "
            "FROM unnest(%s::int[], %s::int[]) v(id, origin) WHERE m.id = v.id",
            (list(entry), list(origin)),
        )
    env.invalidate_all()
    return single


def cutoffs(entries, known):
    """{cutoff of a month: the entry that brings it back the next day, or None}"""
    out, on_day, day = {}, defaultdict(list), timedelta(days=1)
    for entry in entries:
        on_day[known[entry][1]].append(entry)
    by_origin = {e: known[e][2] for e in entries if known[e][2] in entries}
    for entry, first in by_origin.items():
        if known[entry][1] == known[first][1] + day:
            out[first] = entry
    taken, both = {*out, *out.values()}, None
    for entry, some in sorted(entries.items()):
        date = known[entry][1]
        if entry in taken or date != month_end(date) or not on_day.get(date + day):
            continue
        both = both or balances(entries)
        for other in on_day[date + day]:
            same = entries[other] == some and other not in taken
            if same and both[other] == {a: -b for a, b in both[entry].items()}:
                out[entry] = other
                taken |= {entry, other}
                break
    for entry, some in entries.items():
        if entry not in taken and len(some) > 1:
            out[entry] = None
            count["alone"] += 1
    return out


def deferred_lines(origins):
    """{invoice: its lines with what they were booked at}"""
    out = defaultdict(list)
    for some in batches(origins):
        cr.execute(
            "SELECT l.move_id, l.id, l.account_id, l.balance, l.start_date, l.end_date, m.date, "
            "a.account_type LIKE 'income%%' FROM account_move_line l "
            "JOIN account_move m ON m.id = l.move_id JOIN account_account a ON a.id = l.account_id "
            "WHERE l.move_id IN %s AND l.display_type = 'product' "
            "AND (a.account_type LIKE 'income%%' OR a.account_type LIKE 'expense%%') ORDER BY l.id",
            (tuple(some),),
        )
        names = ("id", "account", "balance", "start", "end", "booked", "revenue")
        for move, *rest in cr.fetchall():
            out[move].append(dict(zip(names, rest, strict=True)))
    return {m: [x for x in some if x["end"]] or some for m, some in out.items()}


def divide(amount, day, lines, methods, used, money):
    """[(line, part)] of an amount that came back on a day."""
    if len(lines) == 1:
        return [(lines[0], amount)]
    left = [x for x in lines if (x["id"], day) not in used] or lines
    for line in left:
        if not line["end"]:
            continue
        key = line["id"], "plan"
        if key not in used:
            used[key] = dict(spread(float(line["balance"]), methods, line["start"], line["end"],
                                    line["booked"], money.round))  # fmt: skip
        if not money.compare_amounts(used[key].get(month_end(day), 0), amount):
            return [(line, amount)]
    running = [x for x in left if x["end"] and x["start"] <= day <= month_end(x["end"])] or left
    total, out, rest = sum(x["balance"] for x in running), [], amount
    for line in running[:-1]:
        part = money.round(amount * float(line["balance"] / total)) if total else 0.0
        out.append((line, part))
        rest -= part
    return [*out, (running[-1], money.round(rest))]


def load_parts(single):
    """A pan.deferral.line for each part of an invoice line that comes back on a day."""
    lines = deferred_lines(set(single.values()))
    vals, used = [], {}
    for some in batches(sorted(single)):
        cr.execute(
            "SELECT m.id, m.date, m.company_id, l.account_id, l.balance FROM account_move_line l "
            "JOIN account_move m ON m.id = l.move_id WHERE m.id IN %s ORDER BY m.date, m.id, l.id",
            (tuple(some),),
        )
        items = defaultdict(list)
        for move, *rest in cr.fetchall():
            items[move].append(rest)
        for move, of_entry in items.items():
            mine = lines.get(single[move], [])
            costs = {x["account"] for x in mine}
            for day, company, account, balance in of_entry:
                fits = [x for x in mine if x["account"] == account and x["balance"] * balance > 0]
                if not fits:  # what left the profit and loss, or the deferred account
                    continue
                others = [(b != -balance, a) for *_x, a, b in of_entry if a not in costs]
                other = min(others, default=(True, None))[1]
                if not other:
                    count["other"] += 1
                    continue
                company = env["res.company"].browse(company)
                method = company._pan_deferral_setting("pan_deferral_method")
                for line, part in divide(
                    float(balance), day, fits, method, used, company.currency_id
                ):
                    used[line["id"], day] = True
                    vals.append({
                        "origin_line_id": line["id"], "deferred_account_id": other, "date": day,
                        "kind": "revenue" if line["revenue"] else "expense", "move_id": move,
                        "amount": -part if line["revenue"] else part,
                    })  # fmt: skip
    for some in batches(vals):
        env["pan.deferral.line"].sudo().create(some)
    env.flush_all()


def load_waiting(single):
    """Invoices with dates and no entries of their own: what is still to be deferred of them."""
    cr.execute(
        "SELECT m.id, m.company_id, max(l.end_date) FROM account_move m JOIN account_move_line l "
        "ON l.move_id = m.id WHERE m.state = 'posted' AND m.move_type <> 'entry' "
        "AND l.end_date IS NOT NULL GROUP BY m.id, m.company_id ORDER BY m.id"
    )
    mine = set(single.values())
    found = [row for row in cr.fetchall() if row[0] not in mine]
    how, roots = {}, env["res.company"].search([("parent_id", "=", False)])
    for company in roots:
        how[company.id] = company.pan_deferral_generate
    roots.write({"pan_deferral_generate": "manual"})  # rows, and no entries
    for move_id, company_id, end in found:
        company = env["res.company"].browse(company_id)
        root = company.root_id
        move = env["account.move"].browse(move_id)
        lock = company._get_user_fiscal_lock_date(company.root_id.pan_deferral_journal_id)
        by_hand = how[root.id] == "manual"
        if month_end(end) <= (lock if by_hand else TODAY):
            continue
        kinds = {
            "revenue" if x.account_id.internal_group == "income" else "expense"
            for x in move._pan_deferred_costs()
        }
        if not all(root[ACCOUNT[kind]] for kind in kinds):
            count["nowhere"] += 1
            continue
        move._pan_defer()
        count["later"] += not by_hand and bool(
            env["pan.deferral.line"].search_count([("origin_move_id", "=", move_id)], limit=1)
        )
    env.flush_all()
    for company in roots:
        company.pan_deferral_generate = how[company.id]


NOTES = {
    "both": "Companies with other deferral settings for revenue than for expenses: {}. Open "
    "Accounting has one set for both: the one for expenses was taken. Check the settings.",
    "branch": "Branches with deferral settings of their own: {}. Those of the main company count "
    "for them now.",
    "account": "Deferral settings that Open Accounting refuses: {} left empty. Choose the journal, "
    "or an account of current assets or liabilities, in the settings.",
    "alone": "Grouped deferral entries without the entry that brings them back the next day: {}. "
    "They stay as they are. Check whether that entry was removed on purpose.",
    "other": "Deferral entries without a deferred account: {}. They stay, and their invoice does "
    "not list the amount.",
    "later": "Invoices with a deferral period and no deferral entries: {}. They count in what you "
    "generate at the end of a month. Or set one back to draft and confirm it: that makes its own.",
    "nowhere": "Invoices to be deferred without an account for it in the settings: {}. Choose the "
    "account, set the invoice back to draft and confirm it.",
}


def load():
    if not kept.todo(DONE, [{"id": 1}]):
        return
    load_dates()
    load_settings()
    single = load_entries()
    load_parts(single)
    load_waiting(single)
    for key, text in NOTES.items():
        if count[key]:
            kept.note(text.format(count[key]))
    kept.carried(DONE, [1])


load()
