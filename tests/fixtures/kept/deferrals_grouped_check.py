"""Grouped: a month that was done is done, and the next ones come out as the periods say."""

from collections import defaultdict
from datetime import date

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time
from odoo.exceptions import UserError

START = date.today().replace(day=1)
cr = env.cr
cr.commit = lambda: None
Move, Row = env["account.move"], env["pan.deferral.line"]
ONE = relativedelta(days=1)


def month(n):
    return START + relativedelta(months=n, day=31)


def booked(day):
    env.flush_all()
    cr.execute(
        "SELECT account_id, sum(balance) FROM account_move_line WHERE parent_state = 'posted' "
        "AND date <= %s GROUP BY 1",
        (day,),
    )
    return defaultdict(float, {a: float(b) for a, b in cr.fetchall()})


cr.execute(
    "SELECT count(*) FROM (SELECT id, move_id, date, account_id, balance, parent_state FROM "
    "account_move_line) n FULL JOIN oom_enterprise.test_books o "
    "USING (id, move_id, date, account_id, balance, parent_state) WHERE n.id IS NULL OR o.id IS NULL"
)
assert cr.fetchone()[0] == 0
cutoffs = Move.search([("pan_deferral_cutoff", "=", True)], order="date")
assert cutoffs.mapped("date") == [month(-3), month(-2), month(-1)], cutoffs
assert all(c.pan_deferral_entry_ids.date == c.date + ONE for c in cutoffs)
assert not Row.search([("move_id", "!=", False)])
company = env.company
assert company.pan_deferral_generate == "manual" and company.pan_deferral_method == "full_month"
assert not company.pan_deferred_revenue_account_id, "a fixed asset is refused, and said"


def generate(day):
    env["pan.deferral.cutoff"].create({"company_id": company.id, "date": day}).generate()


# Months -3 and -2 are done: asked again there is nothing to add
for n in (-3, -2):
    try:
        with cr.savepoint():
            generate(month(n))
    except UserError:
        continue
    raise AssertionError(f"month {n} was booked again")
still = {
    901: lambda n: 100 * max(8 - max(n, -5), 0),  # from the start of month -3 to month 8, by month
    902: lambda n: 100 * max(3 - n, 0) + 100 * min(max(2 - n, 0), 3),
}
for n in range(0, 12):
    if n < 8:
        with freeze_time(month(n) + ONE):
            generate(month(n))
    now, after = booked(month(n)), booked(month(n) + ONE)
    wanted = still[901](n) + still[902](n)
    assert abs(now[904] - wanted) < 0.005, (n, now[904], wanted)
    assert abs(now[901] - (1200 - still[901](n) * 1200 / 1200)) < 0.005 or n < 0, (n, now[901])
    if n < 8:
        assert abs(after[904]) < 0.005 and abs(after[901] - 1200) < 0.005, (n, after)
