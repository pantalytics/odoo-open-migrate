"""The books of customer_all7.py after the move, in `odoo shell` on the result: first as they are,
then a year on, with only the daily jobs of Odoo and of the open apps. Every month end is compared
with what customer_all7.py worked out before the move. `BOOKS ok` when all is so. It posts a year
of entries: run it last, on a copy."""

import json
from collections import defaultdict
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time

env = env(context=dict(env.context, active_test=False))
cr = env.cr
wrong = []


def check(what, is_, must=True):
    if is_ != must:
        wrong.append(f"{what}: {is_!r}, not {must!r}")


def ends(n):
    return date.today().replace(day=1) + relativedelta(months=n, day=31)


said = json.loads(env["ir.config_parameter"].sudo().get_param("demo.books"))
account = {code: env["account.account"].search([("code", "=", code)]) for code in said}
check("accounts", all(len(a) == 1 for a in account.values()))

# ---- as it is
Loan, Move = env["pan.loan"], env["account.move"]
state = {loan.name: loan.state for loan in Loan.search([])}
loans = {"New hall": "running", "Taken over": "running", "Not yet": "draft", "Paid": "closed"}
check("loans", state, {**loans, "Never came": "cancel"})
hall = Loan.search([("name", "=", "New hall")])
check("chatter of a loan", "Fixed for five years" in "".join(hall.message_ids.mapped("body")))
check("booked", hall.line_ids.filtered("is_booked").mapped("date"), [ends(n) for n in range(-4, 0)])
check("nothing is missing", Loan.search([]).filtered("has_missing_entries").mapped("name"), [])
waiting = Move.search([("pan_loan_id", "!=", False), ("state", "=", "draft")])
check("loan entries wait", bool(waiting) and set(waiting.mapped("auto_post")) == {"at_date"})
rows = env["pan.deferral.line"].search([])
check("deferred parts", len(rows), 12 + 6)
check("each has its entry", all(r.move_id.date == r.date for r in rows))
check("deferral entries", len(rows.origin_move_id.pan_deferral_entry_ids), 13 + 7)
transfers = {t.name: (t.state, len(t.move_ids)) for t in env["pan.transfer"].search([])}
check("transfers", transfers, {"Office": ("running", 3), "Vans": ("running", 3),
                               "Switched off": ("draft", 0)})  # fmt: skip
meals = env["pan.fiscal.category"].search([])
check("fiscal categories", [(c.code, len(c.account_ids)) for c in meals], [("1201", 2)])
check("percentages", meals.rate_ids.sorted("date_from").mapped("rate"), [31.0, 20.0])
check("no bank is connected", len(env["online.bank.statement.provider"].search([])), 0)

# ---- no key of the bank in any table
cr.execute(
    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
    "AND table_type = 'BASE TABLE'"
)
for (table,) in cr.fetchall():
    cr.execute(f"SELECT count(*) FROM \"{table}\" t WHERE position('KEY-' IN t::text) > 0")
    check(f"a key of the bank in {table}", cr.fetchone()[0], 0)


# ---- a year on
def booked(day):
    env.flush_all()
    cr.execute(
        "SELECT account_id, sum(balance) FROM account_move_line WHERE parent_state = 'posted' "
        "AND date <= %s GROUP BY 1",
        (day,),
    )
    return defaultdict(float, {a: float(b) for a, b in cr.fetchall()})


compared = 0
for n in range(13):
    with freeze_time(ends(n) + timedelta(days=1)):
        for _again in range(20):
            if not Move.search_count(
                [("state", "=", "draft"), ("auto_post", "=", "at_date"), ("date", "<=", ends(n))]
            ):
                break
            Move._autopost_draft_entries()
        env["pan.transfer"]._pan_cron()
        env["pan.transfer"]._pan_cron()
    now = booked(ends(n))
    for code, months in said.items():
        compared += 1
        if abs(now[account[code].id] - months[n]) > 0.005:
            wrong.append(f"{ends(n)} {account[code].name}: {now[account[code].id]} {months[n]}")
check("compared", compared, 13 * 13)
for line in wrong:
    print("BOOKS", line)
if not wrong:
    print("BOOKS ok")
env.cr.rollback()
