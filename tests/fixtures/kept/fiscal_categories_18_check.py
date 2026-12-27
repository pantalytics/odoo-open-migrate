made = {c.code: c for c in env["pan.fiscal.category"].search([])}
assert set(made) == {"1201", "1202"}
assert made["1201"].account_ids.ids == [901, 902] and made["1202"].account_ids.ids == [903]
assert {str(r.date_from): r.rate for r in made["1201"].rate_ids} == {
    "2020-01-01": 31,
    "2025-07-01": 26.5,
}
assert made["1202"].rate == 25
env.cr.execute(
    "SELECT count(*) FROM oom_enterprise.carried WHERE name = 'fleet_disallowed_expenses_rate'"
)
assert env.cr.fetchone()[0] == 0, "a percentage per vehicle stays in the export"
