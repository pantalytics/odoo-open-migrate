"""Enterprise Planning's repeats into Open Planning, after planning.py brought the shifts.

planning_recurrency becomes pan.planning.repeat. It kept the rule and no first time, so the moments
are worked out from the shifts there are: the rhythm most of them are in. A shift that is not where
the rhythm puts it, or that has another person, role or note, was changed by hand and says so, or
the next change of all later ones would undo that. One that was deleted stays away. A repeat with
no shifts to come had stopped: it makes no new ones here either.
"""

import json
from collections import Counter
from datetime import datetime, timedelta

import pytz
from dateutil.relativedelta import relativedelta
from odoo.fields import Datetime
from psycopg2.extras import execute_values

SHIFT, REPEAT = "pan.planning.shift", "pan.planning.repeat"
# What a shift is for, when planning_project.py and planning_sale.py brought it.
LINKS = [n for n in ("project_id", "task_id", "sale_line_id") if n in env[SHIFT]._fields]
UNITS = ("day", "week", "month", "year")
TYPES = {"forever": "forever", "until": "until", "x_times": "number"}

env = env(context={**env.context, "active_test": False, "tracking_disable": True})
cr = env.cr
count = Counter()
NOTES = """
empty|{} repeats have no shifts: they are in the export only.
rule|{} repeats have a rule we do not know. Their shifts are here, without the repeat.
over|{} repeats had no shifts to come: they make no new ones.
loose|{} shifts did not fit in their repeat any more: they are here, each by itself.
"""


def zone(*names):
    return next((n for n in names if n in pytz.all_timezones_set), "UTC")


def local(moment, tz):
    return pytz.utc.localize(moment).astimezone(pytz.timezone(tz)).replace(tzinfo=None)


class Rhythm:
    """The moments a repeat comes to, counted from one of its shifts by the clock of `tz`."""

    def __init__(self, shift, unit, interval, tz):
        self.unit, self.interval, self.tz = unit, interval, tz
        self.wall = local(shift["start"], tz)
        self.length = local(shift["stop"], tz) - self.wall

    def utc(self, wall):
        """As the app does it: a time the clock skips is an hour later, of two the first."""
        zone = pytz.timezone(self.tz)
        try:
            moment = zone.localize(wall, is_dst=None)
        except pytz.NonExistentTimeError:
            moment = zone.localize(wall, is_dst=False)
        except pytz.AmbiguousTimeError:
            moment = zone.localize(wall, is_dst=True)
        return moment.astimezone(pytz.utc).replace(tzinfo=None)

    def at(self, k):
        start = self.wall + relativedelta(**{f"{self.unit}s": self.interval * k})
        begin = self.utc(start)
        return begin, max(self.utc(start + self.length), begin + timedelta(minutes=1))

    def near(self, shift):
        """The number of the moment a shift is closest to."""
        wall = local(shift["start"], self.tz)
        if self.unit in ("day", "week"):
            steps = (wall - self.wall) / timedelta(days=7 if self.unit == "week" else 1)
        else:
            days = (wall - self.wall.replace(year=wall.year, month=wall.month, day=1)).days
            steps = (wall.year - self.wall.year) * 12 + wall.month - self.wall.month
            steps += (days - self.wall.day + 1) / 31
            steps /= 12 if self.unit == "year" else 1
        k = round(steps / self.interval)
        return min((k - 1, k, k + 1), key=lambda i: abs(self.at(i)[0] - shift["start"]))

    def fits(self, shift, k):
        return self.at(k) == (shift["start"], shift["stop"])


def find_rhythm(shifts, unit, interval, tz):
    """The rhythm most of the shifts are in: one or a few may have been moved by hand."""
    seen = {}
    for shift in shifts:
        wall, end = (local(shift[c], tz) for c in ("start", "stop"))
        months = wall.year * 12 + wall.month
        beat = {
            "day": wall.toordinal() % interval, "week": wall.toordinal() % (7 * interval),
            "month": (wall.day, months % interval),
            "year": (wall.day, wall.month, wall.year % interval),
        }[unit]  # fmt: skip
        seen.setdefault((wall.time(), end - wall, beat), [0, shift])[0] += 1
    best = sorted(seen.values(), key=lambda x: -x[0])[:40]
    found = [Rhythm(shift, unit, interval, tz) for _n, shift in best]
    return max(found, key=lambda r: sum(r.fits(s, r.near(s)) for s in shifts))


def place(shifts, rhythm):
    """{old id of a shift: (its number, whether it is where the repeat put it)}, and the number
    the count starts at: one that the first day of the month exists in, like the 31st."""
    near = {s["id"]: rhythm.near(s) for s in shifts}
    out, taken, whole = {}, set(), range(min(near.values()), max(near.values()) + 1)
    for s in shifts:
        k = near[s["id"]]
        if k not in taken and rhythm.fits(s, k):
            out[s["id"]] = (k, True)
            taken.add(k)
    for s in shifts:
        if s["id"] in out:
            continue
        k = near[s["id"]]
        free = [i for i in (k, k - 1, k + 1) if i in whole and i not in taken]
        if free:
            k = min(free, key=lambda i: abs(rhythm.at(i)[0] - s["start"]))
            out[s["id"]] = (k, False)
            taken.add(k)
    first = min(taken)
    while local(rhythm.at(first)[0], rhythm.tz).day != rhythm.wall.day and rhythm.unit in (
        "month", "year",
    ):  # fmt: skip
        first -= 1
    return {old: (k - first, exact) for old, (k, exact) in out.items()}, first


def load_repeats():
    now, places, records, done = Datetime.now(), [], [], []
    more = "".join(f", s.{name}" for name in LINKS)
    cr.execute(
        "SELECT k.recurrency_id AS repeat, s.id, s.resource_id, s.company_id, s.role_id, "
        f"s.template_id, s.start, s.stop, s.allocated_percentage, s.note, s.properties{more} "
        f"FROM {kept._from('planning_slot')} k JOIN {kept.SCHEMA}.moved m "
        "ON m.model = 'planning.slot' AND m.old = k.id JOIN pan_planning_shift s ON s.id = m.new "
        "WHERE k.recurrency_id IS NOT NULL ORDER BY s.start, s.id"
    )
    names, of = [c.name for c in cr.description], {}
    for row in cr.fetchall():
        shift = dict(zip(names, row, strict=True))
        of.setdefault(shift["repeat"], []).append(shift)
    clock = {r.id: r.tz for r in env["resource.resource"].search([])}
    rows = {r["id"]: r for r in kept.rows("planning_recurrency")}
    for old in of.keys() - rows.keys():
        count["loose"] += len(of[old])
    for old, row in rows.items():
        shifts, unit = of.get(old), row.get("repeat_unit")
        interval, kind = row.get("repeat_interval") or 1, TYPES.get(row.get("repeat_type"))
        if not shifts:
            count["empty"] += 1
            continue
        if unit not in UNITS or not kind or not 1 <= interval <= 999:
            count["rule"] += 1
            continue
        company = env["res.company"].browse(row.get("company_id") or 0).exists()
        company = company or env["res.company"].browse(shifts[-1]["company_id"])
        tz = zone(
            clock.get(shifts[-1]["resource_id"]),
            company.resource_calendar_id.tz,
            company.partner_id.tz,
        )
        rhythm = find_rhythm(shifts, unit, interval, tz)
        numbers, first = place(shifts, rhythm)
        count["loose"] += len(shifts) - len(numbers)

        def like(s):
            return (s["resource_id"], s["role_id"], s["template_id"], s["allocated_percentage"],
                    s["note"] or "", *(s[name] for name in LINKS),
                    json.dumps(s["properties"], sort_keys=True))  # fmt: skip

        # What most of its shifts have is what a new one gets; of two the last.
        exact = [s for s in shifts if numbers.get(s["id"], (0, False))[1]] or shifts
        usual = Counter(like(s) for s in exact)
        model = max(enumerate(exact), key=lambda x: (usual[like(x[1])], x[0]))[1]
        last = max(k for k, _exact in numbers.values())
        values = finish(row, kind, rhythm, first, last, shifts[-1]["stop"] > now)
        source = env[SHIFT].browse(model["id"])
        repeat = env[REPEAT].create({
            **values, "company_id": company.id, "tz": tz,
            "repeat_unit": unit, "repeat_interval": interval,
            "shift_values": source._get_copied_values(),
        })  # fmt: skip
        coming = repeat._get_occurrence(repeat.last_index + 1)
        repeat.next_start = coming and coming[0]
        records.append(repeat)
        done.append(row)
        for s in shifts:
            if s["id"] in numbers:
                k, on_time = numbers[s["id"]]
                places.append((s["id"], repeat.id, k, not on_time or like(s) != like(model)))
    if records:
        kept.stamp(env[REPEAT].concat(*records), done)
        kept.moved("planning.recurrency", REPEAT,
                   {r["id"]: p.id for r, p in zip(done, records, strict=True)})  # fmt: skip
        kept.carried("planning_recurrency", [r["id"] for r in done])
        execute_values(
            cr._obj,
            "UPDATE pan_planning_shift s SET repeat_id = p.repeat, repeat_index = p.number, "
            "repeat_changed = p.changed FROM (VALUES %s) p(id, repeat, number, changed) "
            "WHERE p.id = s.id",
            places,
            page_size=1000,
        )
    env.invalidate_all()


def finish(row, kind, rhythm, first, last, goes_on):
    """When the repeat ends, and up to where it was made: one that was deleted stays away."""

    def day(k):
        return local(rhythm.at(first + k)[0], rhythm.tz).date()

    until, number = row.get("repeat_until"), row.get("repeat_number") or 0
    if isinstance(until, datetime):
        until = local(until, rhythm.tz).date()
    if kind == "until" and not until:
        kind = "forever"
    if kind == "number" and max(number, last + 1) > 999:  # more than the app counts to
        kind, until = "until", day(max(number, last + 1) - 1)
    if kind == "until":
        until = max(until, day(last))
    number = max(number, last + 1) if kind == "number" else 0

    def ends():
        return (kind == "number" and number == last + 1) or (
            kind == "until" and day(last + 1) > until
        )

    made, limit = row.get("last_generated_end_datetime"), last + 5000
    while goes_on and made and last < limit and not ends():
        if rhythm.at(first + last + 1)[1] > made:
            break
        last += 1
    if not goes_on and not ends():
        count["over"] += 1
        kind, until, number = "until", day(last), 0
    start, stop = rhythm.at(first)
    return {
        "repeat_type": kind, "repeat_until": until if kind == "until" else False,
        "repeat_number": number, "first_start": start, "first_stop": stop, "last_index": last,
        "first_step": 0,
    }  # fmt: skip


cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.moved WHERE model = 'planning.recurrency' LIMIT 1")
if (
    not cr.fetchall()
    and kept.has("planning_recurrency")
    and "recurrency_id" in kept.columns("planning_slot")
):
    load_repeats()
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(f"Planning: {text.format(count[key])}")
