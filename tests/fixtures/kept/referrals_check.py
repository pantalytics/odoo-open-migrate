users = {u.login: u for u in env["res.users"].search([])}
Referral = env["pan.referral"]
found = {r.name: r for r in Referral.search([])}
assert {n: r.state for n, r in found.items()} == {"Jan": "progress", "Piet": "hired"}
assert all(r.employee_id.name == "Anna" and not r.amount for r in found.values())
# Anna sees their own, Bram sees nobody's.
assert len(Referral.with_user(users["anna"]).search([])) == 2
assert not Referral.with_user(users["bram"]).search([])
assert any("1 were made by a user without an employee" in n for n in said), said
assert any("points and rewards are not here" in n for n in said), said
