"""The report comes to the amounts that the percentages of the backup say."""

Category = env["pan.fiscal.category"].with_context(active_test=False)
made = {(c.code, c.name): c for c in Category.search([])}
assert set(made) == {
    ("1201", "Meals"), ("1202", "Cars (90300)"), ("1202", "Cars (90400)"), (False, "Fines"),
    ("1204", "Empty"),
}, made  # fmt: skip
meals = made["1201", "Meals"]
assert meals.account_ids.ids == [901, 902] and not made[False, "Fines"].active
assert meals.create_date.year == 2024
rates = {str(r.date_from): r.rate for r in meals.rate_ids}
assert rates == {"2020-01-01": 31, "2025-07-01": 26.5}, rates
assert made[False, "Fines"].rate_ids.mapped("rate") == [100], "130% is no percentage"
env.flush_all()
env.cr.execute(
    "SELECT l.id, l.balance * coalesce((SELECT r.rate FROM oom_enterprise.e_account_account_fiscal_rate "
    "r WHERE r.related_account_id = l.account_id AND r.date_from <= l.date AND r.rate <= 100 "
    "ORDER BY date_from DESC LIMIT 1), 0) / 100 FROM account_move_line l "
    "JOIN oom_enterprise.e_account_account a ON a.id = l.account_id "
    "JOIN oom_enterprise.e_account_fiscal_category c ON c.id = a.fiscal_category_id AND c.active"
)
theirs = {i: float(x) for i, x in env.cr.fetchall()}
ours = {r.id: r.disallowed for r in env["pan.fiscal.report"].search([])}
assert len(theirs) == 8 and set(ours) == set(theirs)
assert all(abs(ours[i] - theirs[i]) < 0.005 for i in theirs), (ours, theirs)
