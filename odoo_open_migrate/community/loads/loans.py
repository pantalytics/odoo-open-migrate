"""Enterprise's loans into Open Accounting's (`pan_accounting_loan`).

    account_loan, account_loan_line   pan.loan, pan.loan.line
    a posted entry of the loan        stays as it is, and is linked to the loan. The one that pays a
                                      line is that line's entry, so nothing is booked again
    a draft entry of the loan         goes. Enterprise moves the principal of the next twelve
                                      months to the short-term account on every payment day, and
                                      back the day after. Open Accounting leaves it there. So its
                                      drafts are made in the app's way, for the same payments

No entry is posted here: what is due today already waits for Odoo's own daily job, as it did. The
books stand as Enterprise left them until the next payment day, and on every payment day both apps
have the same on both accounts. The app's plan starts from what the posted entries moved.

Not carried, each said in the report: the asset group of a loan (the group itself is there), the
loan's own properties, and the lines that a loan closed early never booked.
"""

from collections import defaultdict
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from psycopg2.errors import CheckViolation

quiet = "tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack"
quiet += " pan_loan_undo pan_loan_sync_later"
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
TODAY = fields.Date.context_today(env.user)
STATE = {"draft": "draft", "running": "running", "closed": "closed", "cancelled": "cancel"}
count = defaultdict(int)


def entries_of(lines):
    """{loan: its entries} as they are now, each with the line it was made for (`line`) and
    whether it is the payment (`pays`)."""
    loan_of = {line["id"]: line["loan_id"] for line in lines}
    made = kept.select("account_move", "generating_loan_line_id IS NOT NULL") if loan_of else []
    made = {m["id"]: m for m in made if m["generating_loan_line_id"] in loan_of}
    ids = tuple(made) or (0,)
    # What takes one of them back is of the loan too, linked or not
    cr.execute(
        "SELECT id, state, date, reversed_entry_id FROM account_move "
        "WHERE id IN %s OR reversed_entry_id IN %s ORDER BY date, id",
        (ids, ids),
    )
    out = defaultdict(list)
    for i, state, date, takes_back in cr.fetchall():
        said = made.get(i) or made[takes_back]
        line = said["generating_loan_line_id"]
        pays = i in made and bool(said.get("is_loan_payment_move"))
        out[loan_of[line]].append(
            {"id": i, "state": state, "date": date, "line": line, "pays": pays,
             "back": takes_back in made}
        )  # fmt: skip
    return out


def first_day(row, lines, moves):
    """The day the entries start on. Whether a payment on the day of `skip_until_date` itself
    has one is not guessed: its entries say so."""
    skip = row.get("skip_until_date")
    if not skip:
        return False
    with_entry = {m["line"] for m in moves}
    on_the_day = [line for line in lines if line["date"] == skip]
    if on_the_day and moves and not any(line["id"] in with_entry for line in on_the_day):
        return skip + timedelta(days=1)
    return skip


def refusal(row, lines):
    if not row.get("date"):
        return "without a start date"
    if not (row.get("amount_borrowed") or 0) > 0:
        return "without an amount"
    if any(not line["date"] for line in lines):
        return "with a line without a date"
    if any((line["principal"] or 0) < 0 or (line["interest"] or 0) < 0 for line in lines):
        return "with a negative principal or interest"
    return None


def make(row, lines, moves):
    """The loan with its schedule. {old line: new line}"""
    whole = True
    booked = {m["line"] for m in moves if m["pays"] and m["state"] == "posted"}
    if row["state"] == "closed" and any(line["id"] not in booked for line in lines):
        start = first_day(row, lines, moves) or row["date"]
        stay = [x for x in lines if x["id"] in booked or x["date"] < start]
        whole = len(stay) == len(lines)
        count["early"] += not whole
        lines = stay
    start = min([row["date"], *(line["date"] for line in lines)])
    count["earlier"] += start < row["date"]
    alive = kept.alive("account.account", [row[c] for c in ACCOUNTS])
    accounts = {name: row[c] in alive and row[c] for c, name in ACCOUNTS.items()}
    journal = kept.alive("account.journal", [row["journal_id"]])
    loan = env["pan.loan"].with_company(row["company_id"]).create({
        "name": kept.text(row["name"]) or "/", "company_id": row["company_id"], **accounts,
        "journal_id": row["journal_id"] in journal and row["journal_id"],
        "active": row.get("active") is not False, "date": start, "partner_id": False,
        "entries_from": first_day(row, lines, moves), "amount": row["amount_borrowed"],
        # How the bank worked out the schedule is not in the backup
        "method": False, "interest_rate": 0,
    })  # fmt: skip
    kept.stamp(loan, [row])
    new = env["pan.loan.line"].create([
        {"loan_id": loan.id, "date": x["date"], "principal": x["principal"] or 0,
         "interest": x["interest"] or 0} for x in lines
    ])  # fmt: skip
    kept.stamp(new, lines)
    owed = sum(new.mapped("principal"))
    count["differs"] += whole and bool(loan.currency_id.compare_amounts(owed, loan.amount))
    return loan, {x["id"]: line.id for x, line in zip(lines, new, strict=True)}


ACCOUNTS = {
    "long_term_account_id": "long_term_account_id",
    "short_term_account_id": "short_term_account_id",
    "expense_account_id": "interest_account_id",
}


def link(loan, new, moves):
    """The posted entries are of the loan now, and pay their line. An entry that takes another
    back is found by that one, as with the app's own."""
    ids = [m["id"] for m in moves if m["state"] == "posted" and not m["back"]]
    if ids:
        cr.execute("UPDATE account_move SET pan_loan_id = %s WHERE id = ANY(%s)", (loan.id, ids))
        env.invalidate_all()
    for move in moves:
        if not (move["pays"] and move["state"] == "posted" and move["line"] in new):
            continue
        entry = env["account.move"].browse(move["id"])
        line = env["pan.loan.line"].browse(new[move["line"]])
        if entry._pan_is_reversed() and line.move_id:
            continue
        due = entry.line_ids.filtered(
            lambda item: item.account_id == loan.short_term_account_id and item.balance < 0
        )
        exact = due.filtered(
            lambda item, line=line: (
                not loan.currency_id.compare_amounts(-item.balance, line.payment)
            )
        )
        line.write({"move_id": entry.id, "payment_item_id": (exact or due)[:1].id})


def plan(loan, new, moves):
    """The entries still to come, as drafts that post themselves on their day."""
    lines = loan.line_ids.filtered(lambda line: line.date >= loan._pan_first_day())
    principal = defaultdict(float)
    for line in lines:
        principal[fields.Date.to_string(line.date)] += line.principal
    moved = loan._pan_moved(loan._pan_valid_moves())
    moved = {fields.Date.to_string(day): amount for day, amount in moved.items()}
    loan.plan = {"moved": moved, "principal": dict(principal)}
    if loan.state != "running":
        return env["account.move"]
    drafts = [m for m in moves if m["state"] == "draft"]
    planned = {new.get(m["line"]) for m in drafts if m["pays"]}
    open_lines = lines.filtered(
        lambda line: not line.is_booked and not loan.currency_id.is_zero(line.payment)
    )
    wanted = open_lines.filtered(lambda line: line.date > TODAY or line.id in planned)
    count["missing"] += len(open_lines - wanted)
    first_open = loan._pan_first_open_day()
    locked = wanted.filtered(lambda line: line.date < first_open)
    count["locked"] += len(locked)
    wanted -= locked
    old = env["account.move"].browse([m["id"] for m in drafts])
    kept.replaced("account.move", old.ids, "entries of a loan that the open app planned again")
    old._pan_take_back()
    if not wanted:
        return env["account.move"]
    first = min(wanted.mapped("date"))
    loan._pan_plan(lines, first)
    due, per_day = loan._pan_reclassify(first), wanted.grouped("date")
    vals = [
        {**loan._pan_entry_vals(day, per_day.get(day, lines.browse()), due.get(day, 0)),
         "auto_post": "at_date"}
        for day in sorted({*per_day, *due})
    ]  # fmt: skip
    entries = env["account.move"].with_company(loan.company_id).create(vals)
    for entry in entries:
        paid = per_day.get(entry.date, lines.browse())
        items = entry.line_ids.filtered(
            lambda item: item.account_id == loan.short_term_account_id and item.balance < 0
        ).sorted("id")
        for line, item in zip(paid, items[len(items) - len(paid) :], strict=True):
            line.write({"move_id": entry.id, "payment_item_id": item.id})
    kept.made("account.move", entries.ids, "the entries of a loan that are still to come")
    return entries


def load_loans():
    rows = kept.todo("account_loan")
    if not rows:
        return
    lines, refused = defaultdict(list), defaultdict(int)
    for line in kept.rows("account_loan_line", order="date, id"):
        lines[line["loan_id"]].append(line)
    entries = entries_of([line for row in rows for line in lines[row["id"]]])
    loans, all_lines, done = {}, {}, []
    for row in rows:
        why = refusal(row, lines[row["id"]])
        if not why:
            before = dict(count)
            try:
                with cr.savepoint():
                    moves = entries[row["id"]]
                    loan, new = make(row, lines[row["id"]], moves)
                    link(loan, new, moves)
                    loan.state = STATE[row["state"]]
                    plan(loan, new, moves)
                    env.flush_all()
            except (UserError, CheckViolation):
                env.invalidate_all()
                count.clear()
                count.update(before)
                why = "that Open Accounting refuses"
        if why:
            refused[why] += 1
            continue
        loans[row["id"]] = loan.id
        all_lines |= new
        done += [m["id"] for m in moves]
        count["asset"] += bool(row.get("asset_group_id"))
        count["properties"] += bool(row.get("loan_properties"))
    kept.chatter("account.loan", "pan.loan", loans)
    kept.moved("account.loan.line", "pan.loan.line", all_lines)
    kept.carried("account_loan", list(loans))
    kept.carried("account_loan_line", list(all_lines))
    kept.carried("account_move", done)
    for why, number in sorted(refused.items()):
        kept.note(f"Loans {why}: {number} not carried. Their entries are there, and a draft one "
                  "still posts itself on its date.")  # fmt: skip
    say()


NOTES = {
    "early": "Loans closed before the end: {}. Their schedule stops at the last payment that was "
    "booked. The payments after it are in the export.",
    "earlier": "Loans with a payment before their start date: {}. They start on the day of that "
    "payment.",
    "differs": "Loans whose principal does not add up to the amount borrowed: {}. Their entries go "
    "on, but correct the schedule before you change anything else on the loan.",
    "missing": "Payments of a loan in the past without a posted entry: {}. Nothing is booked for "
    "them: open the loan and choose what is missing.",
    "locked": "Payments of a loan in a locked period that were not posted: {}. They have no entry. "
    "Open the period, or change the schedule.",
    "asset": "Loans that belong to an asset group: {}. The group is there, the loan does not say "
    "which one it is. The export does.",
    "properties": "Loans with properties of your own: {}. The properties are in the export.",
}


def say():
    for key, text in NOTES.items():
        if count[key]:
            kept.note(text.format(count[key]))


load_loans()
