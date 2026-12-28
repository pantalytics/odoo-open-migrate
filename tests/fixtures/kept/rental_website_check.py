# What rental_website.sql has to look like: what has no place is not guessed, and is counted.
company = {i: env["res.company"].browse(i) for i in (1, 9001, 9002, 9003)}
shelf = env["stock.warehouse"].search([("company_id", "=", 1)], limit=1).lot_stock_id
assert company[1].pan_rental_location_id == shelf
assert not any(company[i].pan_rental_location_id for i in (9001, 9002, 9003))
assert [c.pan_closed_mon for c in company.values()] == [True, False, True, False]
shortest = [(c.pan_rental_min_duration, c.pan_rental_min_unit) for c in company.values()]
assert shortest[2] == (1, "month") and not any(length for length, _unit in shortest[:2]), shortest
env.cr.execute("SELECT id, pan_rental_tz FROM before_clock")
assert company[9001].pan_rental_tz == (dict(env.cr.fetchall())[9001] or False)
assert company[9002].pan_rental_tz == "Asia/Tokyo"
