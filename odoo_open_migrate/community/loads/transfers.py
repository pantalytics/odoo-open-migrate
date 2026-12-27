"""Enterprise's automatic transfers into Open Accounting's (`pan_accounting_transfer`).

    account_transfer_model        pan.transfer. In progress is running, disabled is draft
    account_transfer_model_line   pan.transfer.line, with its percentage, partners and analytic
                                  accounts
    its posted entries            stay and are linked to it. Open Accounting counts what was booked
                                  up to the end of a period less what the transfer moved, so a
                                  period that was moved is done
    its draft entries             go when the transfer runs on: the app counts only what is posted,
                                  so it books that period itself, and a draft that is posted after
                                  that would move it twice. Of a transfer that is a draft they stay

Nothing is moved here: the app's daily job does that, from the first period that is over.

Counting anew may come out differently for a period that is done. When that is because an entry was
booked in it afterwards, that part is still due and the next run moves it. When it is only the
rounding or the analytic account, the transfer starts on the first day after its last entry
instead: what was done stays done.

What Enterprise does with the percentage of a line that has a filter is not in its documentation.
So a transfer with filters runs on only when its own entries say that both apps divide alike. If
not, it is a draft that starts after its last entry, and nothing is late: whoever starts it gets
all that was booked since then.
"""

from collections import defaultdict
from datetime import timedelta

from odoo import Command
from odoo.exceptions import UserError
from psycopg2.errors import CheckViolation

quiet = "tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack"
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
LOCKS = ("fiscalyear_lock_date", "tax_lock_date", "sale_lock_date", "purchase_lock_date")
LOCKS += ("hard_lock_date",)
count = defaultdict(int)


class Undo(Exception):
    """Ends a savepoint whose work was only to look at."""


def lines_of(rows, partners, analytics):
    """[values], or None when one has a filter that is not what it was, or a filter and 0%."""
    out = []
    for row in rows:
        who, what = partners.get(row["id"], []), analytics.get(row["id"], [])
        there = kept.alive("res.partner", who) >= set(who)
        if not there or not kept.alive("account.analytic.account", what) >= set(what):
            return None
        if not row["percent"]:
            if who or what:
                return None
            count["zero"] += 1  # moves nothing
            continue
        out.append({
            "account_id": row["account_id"], "sequence": row.get("sequence") or 10,
            "percent": row["percent"], "partner_ids": [Command.set(who)],
            "analytic_account_ids": [Command.set(what)],
        })  # fmt: skip
    return out


def as_booked(transfer, last):
    """[items] the app would still book in the periods up to `last` that are done, had nothing
    been locked. Looked at in a savepoint, nothing of it stays."""
    found = []
    ends = [day for day in transfer._pan_periods()[0] if day <= last]
    if not ends:
        return found
    before = transfer.move_ids
    try:
        with cr.savepoint():
            company = transfer.company_id
            locks = [name for name in LOCKS if name in company._fields]
            cr.execute(f"UPDATE res_company SET {', '.join(f'{c} = NULL' for c in locks)}")
            env.invalidate_all()
            transfer._pan_make_entries(ends)
            entries = transfer.move_ids - before
            found = [(i.account_id.id, i.balance) for i in entries.line_ids]
            raise Undo
    except Undo:
        env.invalidate_all()
    return found


def go_on(transfer):
    """Where the transfer goes on, see the text above."""
    filters = any(line.has_filter for line in transfer.line_ids)
    moved = transfer.move_ids.filtered(lambda move: move.state == "posted")
    if not moved:
        if filters:
            transfer.state = "draft"
            count["filters"] += 1
        return
    last = max(moved.mapped("date"))
    per_account = defaultdict(float)
    items = as_booked(transfer, last)
    for account, balance in items:
        per_account[account] += balance
    if not items:
        return
    cents = transfer.company_id.currency_id.rounding * (len(moved) + 1)
    rounding = max(map(abs, per_account.values())) <= cents
    if not rounding and not filters:
        count["late"] += 1
        return
    start = last + timedelta(days=1)
    transfer.state = "draft"
    if transfer.date_stop and start > transfer.date_stop:
        count["over"] += 1  # it moved all it had to
        return
    transfer.date_start = start
    if rounding:
        transfer.state = "running"
    count["rounding" if rounding else "filters"] += 1


def load_transfers():
    rows = kept.todo("account_transfer_model")
    if not rows:
        return
    lines = defaultdict(list)
    for line in kept.rows("account_transfer_model_line", order="sequence, id"):
        lines[line["transfer_model_id"]].append(line)
    model = "account.transfer.model"
    sources = kept.many(model, "account.account")
    partners = kept.many(f"{model}.line", "res.partner")
    analytics = kept.many(f"{model}.line", "account.analytic.account")
    entries = defaultdict(list)
    for move in kept.select("account_move", "transfer_model_id IS NOT NULL"):
        entries[move["transfer_model_id"]].append(move["id"])
    new, new_lines, refused, running = {}, {}, 0, []
    for row in rows:
        journal = env["account.journal"].browse(row["journal_id"]).exists()
        vals = lines_of(lines[row["id"]], partners, analytics)
        if vals is None or not journal or not row.get("date_start"):
            refused += 1
            continue
        try:
            with cr.savepoint():
                transfer = env["pan.transfer"].with_company(journal.company_id).create({
                    "name": kept.text(row["name"]) or "/", "journal_id": journal.id,
                    "company_id": journal.company_id.id, "frequency": row["frequency"],
                    "active": row.get("active") is not False, "date_start": row["date_start"],
                    "date_stop": row.get("date_stop") or False,
                    "account_ids": [Command.set(sources.get(row["id"], []))],
                    "line_ids": [Command.create(v) for v in vals],
                })  # fmt: skip
                env.flush_all()
        except (UserError, CheckViolation):
            env.invalidate_all()
            refused += 1
            continue
        kept.stamp(transfer, [row])
        cr.execute(
            "UPDATE account_move SET pan_transfer_id = %s WHERE id = ANY(%s)",
            (transfer.id, entries[row["id"]]),
        )
        env.invalidate_all()
        new[row["id"]] = transfer.id
        some = [x for x in lines[row["id"]] if x["percent"]]
        new_lines |= {x["id"]: y for x, y in zip(some, transfer.line_ids.ids, strict=True)}
        kept.carried("account_move", entries[row["id"]])
        if row["state"] == "in_progress":
            running.append(transfer)
    start(running)
    kept.chatter(model, "pan.transfer", new)
    kept.moved(f"{model}.line", "pan.transfer.line", new_lines)
    kept.carried("account_transfer_model", list(new))
    kept.carried("account_transfer_model_line", list(new_lines))
    if refused:
        kept.note(
            f"Automatic transfers that Open Accounting refuses: {refused} not carried. They lack a "
            "journal, a start date or part of a filter, have a filter with 0%, or move an account "
            "that it does not move. Their entries stay."
        )
    for key, text in NOTES.items():
        if count[key]:
            kept.note(text.format(count[key]))


def start(running):
    """As its button does, without a first run."""
    for transfer in running:
        try:
            with cr.savepoint():
                if not transfer.account_ids or not transfer.line_ids:
                    raise UserError("empty")
                transfer.state = "running"
                transfer._pan_check_others()
                env.flush_all()
        except UserError:
            env.invalidate_all()
            count["draft"] += 1
            continue
        go_on(transfer)
        if transfer.state != "running":
            continue
        drafts = transfer.move_ids.filtered(
            lambda move, first=transfer.date_start: move.state == "draft" and move.date >= first
        )
        if drafts:
            count["replaced"] += len(drafts)
            why = "draft entries of an automatic transfer that the open app books itself"
            kept.replaced("account.move", drafts.ids, why)
            drafts._pan_take_back()


NOTES = {
    "draft": "Automatic transfers that ran and are a draft now: {}. They have no accounts, or one "
    "that another transfer moves too, or go round in a circle. Change them and press Start.",
    "late": "Automatic transfers with something booked in a period they had moved already: {}. The "
    "next run moves that part, in its own period or in the first one that is open.",
    "rounding": "Automatic transfers whose earlier entries differ in a cent of rounding or in the "
    "analytic account: {}. They start on the day after their last entry: that is not corrected.",
    "filters": "Automatic transfers with filters that are a draft now: {}. Their earlier entries "
    "do not show that both apps divide alike. Check the percentages and press Start: what was "
    "booked since their last entry goes over then.",
    "over": "Automatic transfers that ended, and are a draft now: {}. What they moved stays.",
    "replaced": "Draft entries of automatic transfers: {} removed. The next run books those "
    "periods itself, with what is booked on the accounts by then.",
    "zero": "Lines of automatic transfers of 0%: {} left out. They moved nothing.",
}
load_transfers()
