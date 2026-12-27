"""Nothing booked changed, and a year on every account has what the schedule says."""

from collections import defaultdict
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time

TODAY = date.today()
YEAR = relativedelta(months=12)
Loan = env["pan.loan"].with_context(active_test=False)


def loan(name):
    found = Loan.search([("name", "=", name)])
    assert len(found) == 1, (name, found)
    return found


def close(a, b):
    return abs(a - b) < 0.005


def booked(day):
    """{account: balance} of what is posted up to `day`"""
    env.flush_all()
    env.cr.execute(
        "SELECT account_id, sum(balance) FROM account_move_line WHERE parent_state = 'posted' "
        "AND date <= %s AND account_id IN (901, 902, 903) GROUP BY 1",
        (day,),
    )
    return defaultdict(float, {a: float(b) for a, b in env.cr.fetchall()})


# -- as it was: every posted item, and no entry more on any day
env.cr.execute(
    "SELECT count(*) FROM (SELECT id, move_id, date, account_id, balance FROM account_move_line "
    "WHERE parent_state = 'posted') n FULL JOIN (SELECT * FROM oom_enterprise.test_books WHERE "
    "parent_state = 'posted') o USING (id, move_id, date, account_id, balance) "
    "WHERE n.id IS NULL OR o.id IS NULL"
)
assert env.cr.fetchone()[0] == 0

states = {x.name: x.state for x in Loan.search([])}
assert states == {
    "Building": "running", "Lathe": "running", "Van": "draft", "Desk": "closed", "Press": "closed",
    "Boat": "cancel", "Oven": "running", "Roof": "running", "Shed": "running",
}, states  # fmt: skip
assert not Loan.search([("name", "=", "Nothing")])
building = loan("Building")
assert len(building.line_ids) == 36
assert building.line_ids.filtered("is_booked") == building.line_ids.filtered(
    lambda x: x.date < TODAY
)
assert all(x.payment_item_id.account_id.id == 902 for x in building.line_ids)
assert "five years" in " ".join(building.message_ids.mapped("body"))
assert building.create_date.date() == date(2024, 3, 1) and not building.has_missing_entries
assert not loan("Desk").active and not loan("Desk").has_missing_entries
assert len(loan("Press").line_ids) == 6 and not loan("Press").has_missing_entries
assert not loan("Van").move_ids and not loan("Boat").move_ids
assert loan("Oven").has_missing_entries  # the payment that was lost, and nothing is made up for it
lathe = loan("Lathe")
assert lathe.entries_from and all(
    bool(x.move_id) == (x.date >= lathe.entries_from) for x in lathe.line_ids
)
assert not lathe.has_missing_entries

# -- Enterprise's drafts went, the app's wait for their day
env.cr.execute("SELECT count(*) FROM account_move WHERE state = 'draft' AND id < 1000000")
assert env.cr.fetchone()[0] == 0
waiting = env["account.move"].search([("state", "=", "draft")])
assert waiting and all(m.auto_post == "at_date" and m.pan_loan_id for m in waiting)
assert min(waiting.mapped("date")) >= TODAY

# -- a year on. By the schedule alone: what is due within twelve months is short
running = Loan.search([("state", "=", "running")])
start = booked(TODAY - timedelta(days=1))
first_day = {x: x.entries_from or x.date for x in running}
long_before = {
    x: sum(i.balance for i in x._pan_valid_moves().line_ids if i.account_id.id == 901)
    for x in running
}


def expected(day):
    out = defaultdict(float)
    for x in running:
        lines = [y for y in x.line_ids if y.date >= first_day[x]]
        new = [y for y in lines if TODAY <= y.date <= day]
        moved = long_before[x]
        if new:
            last = max(y.date for y in new)
            # each day a payment comes within twelve months it becomes short
            days = [y.date - YEAR for y in lines if last < y.date - YEAR <= day]
            until = max([last, *days])
            moved = sum(y.principal for y in lines if y.date - YEAR <= until)
        out[901] += moved - long_before[x]
        out[903] += sum(y.interest for y in new)
        out[902] -= moved - long_before[x] + sum(y.interest for y in new)
    return out


env.cr.commit = lambda: None
for months in range(13):
    end = TODAY + relativedelta(months=months, day=31)
    with freeze_time(end):
        while env["account.move"].search_count(
            [("state", "=", "draft"), ("auto_post", "=", "at_date"), ("date", "<=", end)]
        ):
            env["account.move"]._autopost_draft_entries()
    now, wanted = booked(end), expected(end)
    for account in (901, 902, 903):
        assert close(now[account] - start[account], wanted[account]), (
            end, account, now[account] - start[account], wanted[account],
        )  # fmt: skip
    assert not building.has_missing_entries and not lathe.has_missing_entries


# -- the same per loan on each payment day, against the entries Enterprise had planned itself
def by_loan(sql):
    env.cr.execute(sql)
    out = defaultdict(list)
    for name, day, account, balance in env.cr.fetchall():
        out[name, account].append((day, float(balance)))
    return lambda name, account, day: sum(b for d, b in out[name, account] if d <= day)


env.flush_all()
theirs = by_loan(
    "SELECT o.name, b.date, b.account_id, b.balance FROM oom_enterprise.test_books b "
    "JOIN oom_enterprise.e_account_move m ON m.id = b.move_id "
    "JOIN oom_enterprise.e_account_loan_line l ON l.id = m.generating_loan_line_id "
    "JOIN oom_enterprise.e_account_loan o ON o.id = l.loan_id"
)
ours = by_loan(
    "SELECT o.name, l.date, l.account_id, l.balance FROM account_move_line l "
    "JOIN account_move m ON m.id = l.move_id LEFT JOIN account_move r ON r.id = m.reversed_entry_id "
    "JOIN pan_loan o ON o.id = coalesce(m.pan_loan_id, r.pan_loan_id) WHERE m.state = 'posted'"
)
compared = 0
for x in running:
    # what was never paid is still in the long term account at Enterprise, and short here
    lost = sum(y.principal for y in x.line_ids if not y.move_id and y.date >= first_day[x])
    for y in x.line_ids:
        if TODAY <= y.date <= TODAY + YEAR:
            for account, extra in ((901, lost), (902, -lost), (903, 0)):
                a, b = ours(x.name, account, y.date), theirs(x.name, account, y.date) + extra
                assert close(a, b), (x.name, y.date, account, a, b)
                compared += 1
assert compared > 150, compared

# -- the app agrees with itself: asked again, it has nothing to add for what is there
with freeze_time(TODAY + relativedelta(months=12, day=31)):
    before = env["account.move"].search_count([])
    (building + lathe).action_make_missing()
    assert env["account.move"].search_count([]) == before
