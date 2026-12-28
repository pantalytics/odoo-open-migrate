from datetime import date

Asset, Line, Move = (
    env["account.asset"].with_context(active_test=False),
    env["account.asset.line"],
    env["account.move"],
)


def asset(name):
    found = Asset.search([("name", "=", name)])
    assert len(found) == 1, (name, found)
    return found


def lines(name, kind="depreciate"):
    return asset(name).depreciation_line_ids.filtered(lambda x: x.type == kind).sorted("line_date")


def close(a, b):
    return abs(a - b) < 0.005


def totals():
    env.flush_all()
    env.cr.execute("""SELECT count(*) FROM (SELECT account_id, sum(balance) b, count(*) n FROM account_move_line
        WHERE parent_state = 'posted' GROUP BY account_id) t FULL JOIN oom_enterprise.test_totals o USING (account_id)
        WHERE t.b IS DISTINCT FROM o.balance OR t.n IS DISTINCT FROM o.items""")
    return env.cr.fetchone()[0]


assert totals() == 0, "no account changed by a cent"
names = [
    "Bench",
    "Blue van",
    "Drill",
    "Grinder",
    "Lathe",
    "Lathe, new motor",
    "Press",
    "Saw",
    "Welder",
]
assert sorted(Asset.search([]).mapped("name")) == names  # twice loaded, once there
assert not Move.search_count([("state", "=", "draft")]), (
    "Community would post these beside the asset's own"
)

# book values, as Enterprise showed them (an asset without its increases)
for name, book in {"Lathe": 5550, "Lathe, new motor": 600, "Press": 2000, "Drill": 900, "Welder": 700,
                   "Grinder": 120, "Bench": 800, "Saw": 0}.items():  # fmt: skip
    a = asset(name)
    assert close(a.value_residual + a.salvage_value, book), (
        name,
        a.value_residual,
        a.salvage_value,
    )
states = {a.name: a.state for a in Asset.search([])}
assert states == {"Bench": "draft", "Blue van": "removed", "Drill": "open", "Grinder": "open", "Lathe": "open",
                  "Lathe, new motor": "open", "Press": "open", "Saw": "close", "Welder": "open"}, states  # fmt: skip

lathe = asset("Lathe")
assert (len(lines("Lathe")), len(lines("Lathe").filtered("move_check"))) == (60, 5)
assert all(close(x.amount, 90) for x in lines("Lathe"))
assert lathe.depreciation_line_ids.filtered(lambda x: x.type == "create").amount == 5400
assert close(lines("Lathe")[-1].remaining_value, 0) and close(
    lines("Lathe")[-1].depreciated_value, 5310
)
assert (lathe.method_time, lathe.method_number, lathe.method_period) == ("year", 5, "month")
assert lathe.profile_id.name == "Machines, 5 years" and lathe.profile_id.salvage_value == 10
assert lathe.group_ids.name == "Workshop" and lathe.analytic_distribution == {"1": 100}
assert str(lathe.create_date) == "2024-03-01 09:00:00"
assert "Serviced in spring" in "".join(lathe.message_ids.mapped("body"))
assert env["account.move.line"].browse(91911).asset_id == lathe, "the bill knows its asset"
assert env["account.move.line"].search_count([("asset_id", "=", lathe.id)]) == 11
assert "Lathe" in asset("Lathe, new motor").note

van = asset("Blue van")
assert lines("Blue van", "remove").amount == 2000 and lines("Blue van", "remove").move_id.id == 9103
assert van.date_remove == lines("Blue van", "remove").line_date and close(van.value_residual, 0)
assert (
    lines("Press")[0].init_entry and lines("Press")[0].amount == 1000 and len(lines("Press")) == 4
)
assert len(lines("Drill")) == 1, "a paused asset plans nothing"
drill = asset("Drill")
assert drill.pan_on_hold and drill.pan_change_ids.mapped("change_type") == ["pause"]
assert asset("Lathe, new motor").pan_increase_of_id == asset("Lathe")
assert "Paused assets: 1 are on hold." in " ".join(said), said
drill._pan_modify("resume", date.today())
later = lines("Drill").filtered(lambda x: not x.move_check)
assert not drill.pan_on_hold and close(sum(later.mapped("amount")), 900), "Resume goes on"
assert min(later.mapped("line_date")) >= date.today()
assert not asset("Saw").active
assert asset("Bench").method == "degressive" and asset("Bench").days_calc

# a bill makes an asset only on the account where it did
account = env["account.account"].browse
assert account(901).asset_profile_id == lathe.profile_id and lathe.profile_id.open_asset
assert not account(904).asset_profile_id
year = env["account.fiscal.year"].search([])
assert (year.name, year.date_from) == ("Long first year", date(2023, 10, 1))
assert not year.search_count([]) > 1
done = (
    env.cr.execute("SELECT id FROM oom_enterprise.carried WHERE name = 'account_asset'")
    or env.cr.fetchall()
)
assert {i for (i,) in done} == set(range(901, 911)), "911 has no account and goes to the export"

# the job: what is due is booked once, and no posted period again
today = date.today()
due = Line.search([("type", "=", "depreciate"), ("move_id", "=", False), ("init_entry", "=", False), ("line_date", "<=", today),
                   ("asset_id.state", "=", "open")])  # fmt: skip
assert due, "last month's entry of the grinder waited"
before = {x.id: x.move_id.id for x in Line.search([("move_id", "!=", False)])}
count = Move.search_count([])
cron = env.ref("account_asset_management.ir_cron_assets_generator")
assert cron.active
lock = env.company.fiscalyear_lock_date
closed = due.filtered(lambda x: x.line_date <= lock)
assert closed
env["account.asset.compute"].create({}).asset_compute()  # what the job runs, without its commit
assert not closed.move_id, "nothing is posted in a closed month, and nothing moved out of it"
assert Move.search_count([]) == count + len(due - closed)
env.company.fiscalyear_lock_date = False
env["account.asset.compute"].create({}).asset_compute()
assert set(closed.mapped("move_id.date")) == set(closed.mapped("line_date"))
assert Move.search_count([]) == count + len(due)
assert all(Line.browse(i).move_id.id == move for i, move in before.items())
seen = [
    (x.asset_id.id, x.line_date)
    for x in Line.search([("move_id", "!=", False), ("type", "=", "depreciate")])
]
assert len(seen) - len(set(seen)) == 1, "only the welder has two on one day: its revaluation"

# working the plan out again keeps what is posted and ends at the salvage value
posted = lines("Lathe").filtered("move_check")
lathe.compute_depreciation_board()
assert posted <= lines("Lathe") and close(sum(lines("Lathe").mapped("amount")), 5400)
asset("Drill").compute_depreciation_board()
assert close(sum(lines("Drill").mapped("amount")), 1000)
env.cr.rollback()
