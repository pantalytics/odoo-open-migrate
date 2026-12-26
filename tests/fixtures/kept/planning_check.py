# What planning.sql has to look like in Open Planning. Runs after the load script, twice.
from datetime import date, datetime, timedelta

env = env(context={**env.context, "active_test": False})
cr = env.cr


def now(model):
    cr.execute("SELECT old, new_model, new FROM oom_enterprise.moved WHERE model = %s", [model])
    return {old: env[there].browse(new) for old, there, new in cr.fetchall()}


roles, shifts = now("planning.role"), now("planning.slot")
repeats, templates = now("planning.recurrency"), now("planning.slot.template")

assert [(r.name, r.active) for r in roles.values()] == [
    ("Welder", True), ("Night", True), ("Old role", False)
]  # fmt: skip
assert roles[1].color == 4 and roles[1].create_uid.id == 9001
assert roles[1].create_date == datetime(2025, 1, 1)
assert [p["string"] for p in roles[1].shift_properties_definition] == ["Badge", "Customer"]

person = {i: env["resource.resource"].browse(9100 + i) for i in (1, 2, 3, 5, 6)}
assert set(person[1].pan_role_ids.ids) == {roles[1].id, roles[2].id}
assert person[1].pan_default_role_id == roles[2]
assert person[2].pan_default_role_id == roles[1] == person[3].pan_default_role_id
assert not person[6].pan_role_ids

assert sorted(templates) == [1, 2, 3]
assert (templates[3].start_time, templates[3].end_time, templates[3].duration_days) == (9, 0, 3)
wall = templates[3]._get_wall_times(date(2026, 1, 1))
assert wall == (datetime(2026, 1, 1, 9), datetime(2026, 1, 3))
assert not templates[3].active and templates[2].role_id == roles[2]

# Every shift with a moment is here, once, as it was.
cr.execute(
    "SELECT id, state, start_datetime, end_datetime, allocated_hours, allocated_percentage, name "
    "FROM oom_enterprise.e_planning_slot WHERE end_datetime > start_datetime"
)
rows = cr.fetchall()
assert len(rows) == len(shifts) == env["pan.planning.shift"].search_count([])
assert not {9, 10} & set(shifts)
for old, state, start, stop, hours, share, note in rows:
    s = shifts[old]
    assert (s.start, s.stop, s.note or None) == (start, stop, note), old
    assert s.state == ("published" if state == "published" else "draft"), old
    assert abs(s.allocated_hours - (hours or 0)) < 0.001, old
    if old != 8:
        assert abs(s.allocated_percentage - (100 if share is None else share)) < 0.001, old
assert shifts[8].allocated_percentage == 1000 and shifts[8].allocated_hours == 8

one = shifts[1]
assert one.employee_id.id == 9201 and one.user_id.id == 9001 and one.template_id == templates[1]
properties = {p["name"]: p.get("value") for p in one.read(["properties"])[0]["properties"]}
assert properties["aa11"] == "B-7" and properties["bb22"][0] == 9009 and len(properties) == 2
assert one.create_uid.id == 9001 and one.write_date == datetime(2025, 6, 2, 8)
assert not one.to_resend and not one.repeat_changed
assert shifts[2].company_id.id == 1 and not shifts[2].template_id and shifts[2].create_uid.id == 1
assert not shifts[2].to_resend  # a draft was not told to anybody
assert shifts[5].to_resend and shifts[5].swap_requested
assert not shifts[3].resource_id and not shifts[3].sent_resource_id
# What employees see: a shift as it is, or what was put aside of one that was changed.
told = env["pan.planning.shift"]._get_told_fields()
cr.execute("SELECT id FROM pan_planning_shift WHERE to_resend ORDER BY id")
assert [i for (i,) in cr.fetchall()] == sorted((shifts[3] | shifts[5]).ids)
same = " AND ".join(
    f"{name}::text IS NOT DISTINCT FROM {sent}::text" for name, sent in told.items()
)
none = " AND ".join(f"{sent} IS NULL" for sent in told.values())
cr.execute(
    f"SELECT id FROM pan_planning_shift WHERE NOT CASE WHEN to_resend THEN {same} ELSE {none} END"
)
assert not cr.fetchall()
Schedule = env["pan.planning.schedule"]
seen = Schedule.search([]).shift_id
assert seen == env["pan.planning.shift"].search([("state", "=", "published")])
row = Schedule.search([("shift_id", "=", shifts[5].id)])
row = Schedule.with_user(9002).search([("id", "=", row.id)])
assert (row.start, row.note, row.role_id, row.allocated_hours) == (
    shifts[5].start, "Moved", roles[1], 3
)  # fmt: skip
assert not shifts[7].resource_id and shifts[6].resource_id == person[6]

# The repeats: each shift that was not touched is where the app itself counts it.
assert sorted(repeats) == [1, 2, 3, 6, 7]
for repeat in repeats.values():
    for s in repeat.shift_ids.filtered(lambda s: not s.repeat_changed):
        assert repeat._get_occurrence(s.repeat_index) == (s.start, s.stop), s.id
cr.execute("SELECT DISTINCT first_step FROM pan_planning_repeat")
assert cr.fetchall() == [(0,)]
week = repeats[1]
assert week.tz == "Europe/Amsterdam" and week.repeat_type == "forever"
assert week.first_start == datetime(2026, 3, 2, 8)  # not the moved one's hour
changed = week.shift_ids.filtered("repeat_changed")
assert changed == shifts[1000] | shifts[1005] | shifts[1010]
assert shifts[1005].repeat_index == 5 and shifts[1000].repeat_index == 0
assert 7 not in week.shift_ids.mapped("repeat_index")
highest = max(week.shift_ids.mapped("repeat_index"))
assert week.last_index == highest + 1, "the last one was made and deleted: it stays away"
assert week.shift_values["resource_id"] == 9101 and not week.shift_values["note"]
assert week.create_date == datetime(2026, 2, 1)
month = repeats[2]
assert month.tz == "America/New_York" and month.repeat_type == "until"
assert month.first_start == datetime(2026, 1, 31, 13)
assert min(month.shift_ids.mapped("repeat_index")) == 1
assert not month.shift_ids.filtered("repeat_changed")
six = repeats[3]
assert (six.repeat_type, six.repeat_number, six.last_index, six.next_start) == (
    "number",
    6,
    5,
    False,
)
assert repeats[6].repeat_type == "until" and repeats[6].repeat_until == date(2025, 2, 5)
assert not repeats[6].next_start
twelve = repeats[7]
assert (twelve.repeat_number, twelve.last_index, len(twelve.shift_ids)) == (12, 4, 5)
assert not shifts[8000].repeat_id and not shifts[5000].repeat_id
assert not (shifts[7000] | shifts[7010]) <= twelve.shift_ids

sendings = now("planning.planning")
assert (sendings[1].first_day, sendings[1].last_day) == (date(2025, 6, 30), date(2025, 7, 6))
assert sendings[1].include_open and sendings[1].create_uid.id == 9001
assert sendings[1].create_date == datetime(2025, 6, 20, 10) and not sendings[1].line_ids
assert sendings[2].company_id.id == 1 and not sendings[2].first_day

# Who may do what, and nobody heard anything.
manager = env.ref("pan_planning.group_manager")
people = {i: env["res.users"].browse(9000 + i) for i in (1, 2, 3)}
assert manager in people[1].all_group_ids
assert not people[2].has_group("pan_planning.group_planner")
assert not env["pan.planning.shift"].with_user(people[2]).has_access("read")
own = Schedule.with_user(people[2]).search([]).sudo().shift_id
assert shifts[3] | shifts[5] <= own and shifts[1] not in own and shifts[2] not in own
assert own == own.filtered(lambda s: s.state == "published" and s.user_id.id in (9002, False))
assert not env["mail.mail"].search_count([]) and not env["pan.planning.cancelled"].search_count([])
cr.execute("SELECT count(*) FROM oom_enterprise.carried WHERE name = 'planning_slot'")
assert cr.fetchone() == (len(shifts),)
cr.execute("SELECT count(*) FROM mail_message WHERE model = 'oom:planning.slot'")
assert cr.fetchone() == (1,), "a shift has no chatter here: the export has it"

# The app goes on from here: the job makes what is missing, and nothing again or in the past.
before = env["pan.planning.shift"].search([])
for repeat in env["pan.planning.repeat"]._search_due():
    repeat._generate()
made = env["pan.planning.shift"].search([]) - before
assert made and set(made.mapped("state")) == {"draft"}
assert min(made.mapped("start")) > datetime.now() and made.repeat_id <= week | month | twelve
assert len(twelve.shift_ids) == 12
for repeat in made.repeat_id:
    numbers = repeat.shift_ids.mapped("repeat_index")
    assert len(numbers) == len(set(numbers)) and highest + 1 not in week.shift_ids.mapped(
        "repeat_index"
    )
# Publishing says only what is new or was changed, not what people had heard already.
period = [("start", ">", datetime.now()), ("start", "<", datetime.now() + timedelta(days=60))]
env["pan.planning.shift"].search(period)._publish()
last = env["pan.planning.sending"].search([], limit=1, order="id desc")
told = {x.resource_id: (x.new_count, x.changed_count) for x in last.line_ids}
assert told[person[2]] == (0, 1) and told[person[1]] == (1, 0), told  # shift 8000 was a draft
# A change of this and later leaves the three that were changed by hand.
shifts[1003].with_context(repeat_scope="later").write({"note": "From here on"})
assert shifts[1010].note == "Audit" and shifts[1011].note == "From here on"
assert not shifts[1002].note and shifts[1005].start.hour in (8, 9)
env.cr.rollback()
