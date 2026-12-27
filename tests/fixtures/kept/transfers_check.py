"""Nothing booked changed, and a year of the app's own daily job moves what is due, once."""

from collections import defaultdict
from datetime import date

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time

TODAY = date.today()
START = TODAY.replace(day=1)
Transfer = env["pan.transfer"].with_context(active_test=False)
cr = env.cr


def month(n):
    return START + relativedelta(months=n, day=31)


def of(name):
    found = Transfer.search([("name", "=", name)])
    assert len(found) == 1, (name, found)
    return found


def close(a, b):
    return abs(a - b) < 0.005


cr.execute(
    "SELECT count(*) FROM (SELECT id, move_id, date, account_id, balance, parent_state FROM "
    "account_move_line) n FULL JOIN oom_enterprise.test_books o "
    "USING (id, move_id, date, account_id, balance, parent_state) WHERE (n.id IS NULL OR o.id IS NULL) AND o.move_id IS DISTINCT FROM 41001"
)
assert cr.fetchone()[0] == 0  # but the draft of a transfer that runs on: the app books it

states = {t.name: t.state for t in Transfer.search([])}
assert states == {
    "Rent": "running", "New one": "running", "Off": "draft", "Per van": "running",
    "Thirds": "running", "Twice": "draft", "Half": "draft",
}, states  # fmt: skip
rent, van, thirds = of("Rent"), of("Per van"), of("Thirds")
assert len(rent.move_ids) == 3 and len(van.move_ids) == 4 and of("Off").date_stop == month(-2)
assert rent.date_start == month(-5) + relativedelta(days=1), "it still sees what came late"
assert thirds.date_start == START, "a cent of rounding is not corrected"
assert van.date_start == START, "the app has the analytic account on both sides"
assert of("Half").date_start == START and len(of("Half").move_ids) == 4
assert len(rent.line_ids) == 2, "a line of 0% moves nothing"
assert [bool(x.has_filter) for x in van.line_ids] == [True, True, False]


def booked(day, accounts):
    env.flush_all()
    cr.execute(
        "SELECT account_id, sum(balance) FROM account_move_line WHERE parent_state = 'posted' "
        "AND date <= %s AND account_id IN %s GROUP BY 1",
        (day, tuple(accounts)),
    )
    return defaultdict(float, {a: float(b) for a, b in cr.fetchall()})


cr.commit = lambda: None
cron = env.ref("pan_accounting_transfer.ir_cron_transfer")
assert cron.active
env.company.fiscalyear_lock_date = month(-4)
for m in range(0, 11):
    # the first day of the next month: this one is over
    with freeze_time(month(m) + relativedelta(days=1)):
        env["account.move"]._autopost_draft_entries()
        for _again in range(2):  # a second run on the same day moves nothing more
            env["pan.transfer"]._pan_cron()
    now = booked(month(m), range(904, 916))
    # Rent: 85% of all that was booked since it started. 1000 was from before that, in month -6,
    # and in month -5; it starts with month -4
    since = 1000 * (4 + 1 + m) + 400
    before = 1000 * 2
    assert close(now[904], before + since * 0.15), (m, now[904], before + since * 0.15)
    # New one moves per quarter from this month's first quarter end that is over
    assert close(now[907], 1000 * 2), (m, now[907])
    # Van 1 and Demo North each their own months, all of it
    both = [n for n in range(-4, m + 1)]
    assert close(now[913], 1000 * sum(n % 2 == 0 for n in both)), (m, now[913])
    assert close(now[914], 1000 * sum(n % 2 == 1 for n in both)), (m, now[914])
    # Thirds: what it moved in the four months stays, and after it all goes but a cent of rounding
    assert abs(now[908] - 100.01 * 2) < 0.015, (m, now[908])
quarter = booked(month(10), [905])[905]
assert quarter < 1000 * 18 and len(of("New one").move_ids) >= 3
total = booked(month(10), range(904, 917))
assert close(sum(total.values()), 0)
