"""Nothing booked changed, each part is known, and a year on the books say what the periods say."""

from collections import defaultdict
from datetime import date

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time

TODAY = date.today()
START = TODAY.replace(day=1)
cr = env.cr
cr.commit = lambda: None
Move, Row = env["account.move"], env["pan.deferral.line"]


def month(n):
    return START + relativedelta(months=n, day=31)


def close(a, b):
    return abs(a - b) < 0.005


def booked(day):
    env.flush_all()
    cr.execute(
        "SELECT account_id, sum(balance) FROM account_move_line WHERE parent_state = 'posted' "
        "AND date <= %s GROUP BY 1",
        (day,),
    )
    return defaultdict(float, {a: float(b) for a, b in cr.fetchall()})


# bill: [(cost, later, amount a month, first month, last month)], written down once more by hand
PARTS = {
    60001: [(901, 904, 100, -3, 8)],
    60002: [(902, 904, 120, -2, 2), (902, 904, 50, -2, 3)],
    60003: [(903, 905, -100, -1, 4)],
    60004: [(901, 904, -30, -1, 1)],
}


def later(day_month):
    """{deferred account: what is still to come at the end of that month}"""
    out = defaultdict(float)
    for parts in PARTS.values():
        for _cost, account, amount, first, last in parts:
            out[account] += amount * sum(n > day_month for n in range(first, last + 1))
    return out


# -- as it was: every item, drafts too
cr.execute(
    "SELECT count(*) FROM (SELECT id, move_id, date, account_id, balance, parent_state FROM "
    "account_move_line) n FULL JOIN oom_enterprise.test_books o "
    "USING (id, move_id, date, account_id, balance, parent_state) WHERE n.id IS NULL OR o.id IS NULL"
)
assert cr.fetchone()[0] == 0
for number, parts in PARTS.items():
    bill = Move.browse(number)
    entries = Move.search([("pan_deferral_origin_id", "=", number)])
    months = {n for *_x, first, last in parts for n in range(first, last + 1)}
    assert len(entries) == len(months) + 1, (number, entries)
    rows = Row.search([("origin_move_id", "=", number)])
    assert all(r.move_id in entries and r.date == r.move_id.date for r in rows)
    for line, (_cost, account, amount, first, last) in zip(
        bill.invoice_line_ids, parts, strict=True
    ):
        mine = rows.filtered(lambda r, line=line: r.origin_line_id == line).sorted("date")
        sign = -1 if number == 60003 else 1
        assert mine.mapped("date") == [month(n) for n in range(first, last + 1)], (number, line)
        assert all(close(r.amount, sign * amount) for r in mine), mine.mapped("amount")
        assert mine.deferred_account_id.id == account
assert Row.search([("origin_move_id", "=", 60005)]) and not Row.search(
    [("origin_move_id", "=", 60005), ("move_id", "!=", False)]
)
assert not Row.search([("origin_move_id", "in", (60006, 60007))])
line = env["account.move.line"].browse(6000101)
assert (line.start_date, line.end_date) == (month(-4) + relativedelta(days=1), month(8))
assert not env["account.move.line"].browse(6000601).start_date
company = env.company
assert company.pan_deferral_generate == "post" and company.pan_deferral_method == "month"
assert company.pan_deferred_expense_account_id.id == 904
assert company.pan_deferred_revenue_account_id.id == 905

# -- through the year with Odoo's own daily job
for m in range(13):
    with freeze_time(month(m)):
        Move._autopost_draft_entries()
    now, still = booked(month(m)), later(m)
    for account in (904, 905):
        assert close(now[account], still[account]), (m, account, now[account], still[account])
    costs = 1200 - 90 + 900 + 2400 + 10 + 30 - 600  # all invoices, without the deferred part
    assert close(now[901] + now[902] + now[903], costs - still[904] - still[905]), m
assert not Move.search([("pan_deferral_origin_id", "!=", False), ("state", "=", "draft")])

# -- a bill that is taken back and posted again gets the same months from the app, once
bill = Move.browse(60001)
before = booked(month(12))
with freeze_time(month(12)):
    bill.button_draft()
    assert close(booked(month(12))[904], 0)
    bill.action_post()
    after = booked(month(12))
assert all(close(before[a], after[a]) for a in (901, 904)), (before, after)
