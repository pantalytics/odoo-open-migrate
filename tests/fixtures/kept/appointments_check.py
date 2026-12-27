# What appointments.sql has to look like in Open Appointments, after the load scripts, twice.
from datetime import datetime, timedelta

env = env(context={**env.context, "active_test": False})
cr = env.cr


def now(model):
    cr.execute("SELECT old, new_model, new FROM oom_enterprise.moved WHERE model = %s", [model])
    return {old: env[there].browse(new) for old, there, new in cr.fetchall()}


def one(sql):
    cr.execute(sql)
    return cr.fetchone()


types, rooms = now("appointment.type"), now("appointment.resource")
intake, dinner, fair = types[1], types[2], types[3]
assert (intake.name, intake.duration, intake.interval, intake.tz) == (
    "Intake", 0.75, 0.25, "Europe/Amsterdam"
)  # fmt: skip
assert intake.assign == "time_first" and dinner.assign == "auto" and intake.is_published
assert set(intake.user_ids.ids) == {9001, 9002} and intake.location_id.id == 9009
assert intake.videocall == "discuss" and intake.user_capacity == 2 and intake.allow_guests
assert intake.reminder_ids.ids == [9001] and not intake.company_id
assert intake.create_date == datetime(2025, 1, 1) and intake.create_uid.id == 9001
assert "On the type" in "".join(intake.message_ids.mapped("body"))
assert dinner.based_on == "resources" and dinner.manage_capacity and dinner.manual_above == 0.8
assert dinner.resource_ids == rooms[1] | rooms[2] and not dinner.is_published
assert not fair.active and fair.interval > 0.08
assert rooms[1].resource_id.id == 9101 and rooms[1].linked_resource_ids == rooms[2]
assert rooms[1].shareable and rooms[1].capacity == 4 and not rooms[1].resource_calendar_id
assert env["calendar.alarm"].browse(9001).pan_default_reminder

slots = now("appointment.slot")
assert sorted(slots) == [1, 2, 3] and slots[3].end_hour == 24 and slots[2].user_ids.ids == [9002]
questions = now("appointment.question")
assert questions[2].answer_ids.mapped("name") == ["No nuts", "Vegan"]
assert questions[3].question_type == "text" and intake.question_ids == questions[1]

invites = now("appointment.invite")
assert (
    sorted(invites) == [1, 2] and invites[1].short_code == "intake" and invites[1].choice == "all"
)
assert invites[2].user_ids.ids == [9002] and invites[2].choice == "some"

bookings = env["pan.appointment.booking"].search([])
by = {b.event_id.id - 9000: b for b in bookings}
assert sorted(by) == [1, 2, 3, 4, 5, 8] and len(bookings) == 6
states = {i: b.state for i, b in by.items()}
assert states == {
    1: "booked", 2: "no_show", 3: "cancelled", 4: "request", 5: "cancelled", 8: "booked"
}  # fmt: skip
first, table = by[1], by[4]
assert first.partner_id.id == 9006 and first.guest_ids.ids == [9005] and first.user_id.id == 9001
assert first.token == "meet-1" and first.invite_id == invites[1] and first.places == 1
assert first.create_date == datetime(2025, 2, 1) and first.start == first.event_id.start
assert sorted(first.answer_ids.mapped("value")) == ["The old one", "Vegan"]
assert table.partner_id.id == 9005 and not table.user_id and table.places == 5
assert {(x.resource_id, x.capacity_used) for x in table.line_ids} == {(rooms[1], 4), (rooms[2], 2)}
assert set(table.answer_ids.value_answer_id.mapped("name")) == {"Vegan", "No nuts"}

# No meeting is another one, and nobody heard anything.
same = one("SELECT events, people, mail, message FROM oom_enterprise.test_before")
assert same[:2] == one(
    "SELECT (SELECT md5(string_agg(e::text, '|' ORDER BY id)) FROM calendar_event e), "
    "(SELECT md5(string_agg(e::text, '|' ORDER BY id)) FROM calendar_attendee e)"
)
assert not one(f"SELECT count(*) FROM mail_mail WHERE id > {same[2] or 0}")[0]
assert not one(f"SELECT count(*) FROM mail_message WHERE id > {same[3]}")[0]

users = env["res.users"].browse([9001, 9002, 9003])
got = [[u.has_group(f"pan_appointments.group_{g}") for g in ("manager", "user")] for u in users]
assert got == [[True, True], [False, True], [False, True]]
assert not users[1].has_group("base.group_partner_manager")

by_event = {b.event_id.id: b for b in env["pan.appointment.booking"].search([])}
assert not by_event[9001].own_reminders, "the same as the type"
assert by_event[9004].own_reminders and by_event[9004].reminder_ids.ids == [9002]

cr.execute("SELECT name, id FROM oom_enterprise.carried")
carried = set(cr.fetchall())
assert ("calendar_event", 9001) in carried and ("calendar_event", 9006) not in carried
assert ("appointment_invite", 3) not in carried and ("appointment_answer_input", 5) not in carried
text = "\n".join(said)
for words in (
    "6 bookings each have their meeting", "1 meetings were booked for a type that is gone",
    "1 booked meetings do not end after", "1 bookings do not say how they stand",
    "1 bookings were of a meeting that is archived", "1 types had no time zone",
    "1 types were for a period without", "1 opening hours have no time",
    "1 opening hours were only for people", "1 links to book have a code",
    "1 links to book were to no type", "1 links to book were for people",
    "1 questions had to be chosen",
    "1 appointment types were published", "1 types had a maximum number", "1 answers chose",
    "1 answers belong to no booking",
):  # fmt: skip
    assert words in text, words

# The work goes on. What was sent for a booking to come is the type's reminder, once.
Booking = env["pan.appointment.booking"]


def mails():
    return env["mail.mail"].sudo().search([("model", "=", Booking._name)], order="id")


env.company.email = "us@ap.example.com"
due = first.start - timedelta(days=1)
cr.execute(
    "UPDATE pan_appointment_booking SET start = start - interval '9 days 60 minutes', "
    "stop = stop - interval '9 days 60 minutes' WHERE id = %s", [first.id]
)  # fmt: skip
env.invalidate_all()
Booking.with_context(lastcall=datetime.now() + timedelta(days=-30))._remind_customers()
assert len(mails()) == 2, "the customer and the guest, once"
Booking.with_context(lastcall=datetime.now())._remind_customers()
assert len(mails()) == 2
Booking.browse(first.id).write({"start": due, "stop": due + timedelta(minutes=45)})
assert first.event_id.start == due and len(first.event_id.search([("id", "=", 9001)])) == 1
first._cancel("Ill")
assert first.state == "cancelled" and not first.event_id.active
start = datetime.now().replace(microsecond=0) + timedelta(days=5)
new = Booking.create({"type_id": intake.id, "start": start, "user_id": 9002, "partner_id": 9008})
assert new.event_id and new.stop - new.start == timedelta(minutes=45)
table.action_confirm()
assert table.state == "booked"
env.cr.rollback()
