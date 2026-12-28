"""What Enterprise's Rental had for the website into Open Rental: Website (`pan_website_rental`).

    res.company.renting_forbidden_mon to _sun    the days the shop is closed
    res.company.renting_minimal_time_duration    Shortest Rental, with its unit
      and renting_minimal_time_unit
    website.tz                                   Rental Time Zone of the company

The app has one clock per company. Websites of one company with different clocks have no place: the
company keeps the clock it has, and it is counted.
"""

from collections import Counter

import pytz

DONE = "rental.website"  # so that a second run leaves what a person changed since
CLOSED = [
    "pan_closed_mon",
    "pan_closed_tue",
    "pan_closed_wed",
    "pan_closed_thu",
    "pan_closed_fri",
    "pan_closed_sat",
    "pan_closed_sun",
]
UNITS = {"hour", "day", "week", "month"}
env = env(context={**env.context, "active_test": False})
count = Counter()
NOTES = """
clock|{} companies had websites with different time zones. Rental has one per company: check it in
 the settings.
unit|{} companies had a shortest rental in a unit we do not know. It is in the export only.
"""


def load_companies():
    rows = kept.rows("res_company")
    alive = kept.alive("res.company", {r["id"] for r in rows})
    for row in rows:
        if row["id"] not in alive:
            continue
        days = {name: row.get(f"renting_forbidden_{name[-3:]}") for name in CLOSED}
        values = {name: closed for name, closed in days.items() if closed is not None}
        length = row.get("renting_minimal_time_duration")
        unit = row.get("renting_minimal_time_unit")
        if length and unit not in UNITS:
            count["unit"] += 1
        elif length is not None:
            values["pan_rental_min_duration"] = max(length, 0)
            values["pan_rental_min_unit"] = unit if unit in UNITS else "hour"
        env["res.company"].browse(row["id"]).write(values)


def load_clocks():
    clocks, zones = {}, set(pytz.all_timezones)
    websites = {w.id: w for w in env["website"].search([])}
    for row in kept.rows("website"):
        if row["id"] in websites and row.get("tz") in zones:
            clocks.setdefault(websites[row["id"]].company_id, set()).add(row["tz"])
    for company, found in clocks.items():
        if len(found) == 1:
            company.pan_rental_tz = found.pop()
        else:
            count["clock"] += 1
    kept.carried("website", list(websites))


env.cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.carried WHERE name = %s", [DONE])
if not env.cr.fetchall():
    load_companies()
    load_clocks()
    kept.carried(DONE, [1])
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(f"Rental: {text.format(count[key])}")
