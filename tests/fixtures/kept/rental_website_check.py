# What rental_website.sql has to look like: what has no place is not guessed, and is counted.
company = {i: env["res.company"].browse(i) for i in (1, 9001, 9002, 9003)}
shelf = env["stock.warehouse"].search([("company_id", "=", 1)], limit=1).lot_stock_id
assert company[1].pan_rental_location_id == shelf
assert not any(company[i].pan_rental_location_id for i in (9001, 9002, 9003))
assert [c.pan_closed_mon for c in company.values()] == [True, False, True, False]
assert [c.pan_rental_min_hours for c in company.values()] == [0, 0, 720, 0]
env.cr.execute("SELECT id, pan_rental_tz FROM before_clock")
assert company[9001].pan_rental_tz == (dict(env.cr.fetchall())[9001] or False)
assert company[9002].pan_rental_tz == "Asia/Tokyo"
