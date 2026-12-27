"""The bookings of Enterprise Appointments into Open Appointments, after appointments.py.

In Enterprise a booking is a `calendar.event` with more on it. The meeting is Community's own: it
stays as it is, with its people, reminders, messages and link for a video call. Its booking
(`pan.appointment.booking`) points to it:

    appointment_status               state; a meeting that is archived is a cancelled booking
    appointment_booker_id            the customer; else the first who is at it and is not the person
    the others at the meeting        guests
    access_token                     token
    appointment_booking_line         the resources, and for how many people it is
    appointment_answer_input         what the customer answered

Open Appointments makes them as an import: it checks, makes and sends nothing. A customer is
reminded by the type from now on, of what is still to come only; the person by the meeting.
"""

from collections import Counter

BOOKING = "pan.appointment.booking"
STATES = ("request", "booked", "attended", "no_show", "cancelled")
# What Enterprise put on a meeting and has a place, or follows from something that has.
MEETING = """id appointment_type_id appointment_status appointment_booker_id appointment_invite_id
    access_token"""
LINE = """id create_uid create_date write_uid write_date appointment_resource_id appointment_type_id
    calendar_event_id capacity_reserved capacity_used event_start event_stop"""
ANSWER = """id create_uid create_date write_uid write_date appointment_type_id calendar_event_id
    partner_id question_id value_answer_id value_text_box"""
NOTES = """
done|{} bookings each have their meeting: no meeting was moved or made, and nobody got a mail.
type|{} meetings were booked for a type that is gone. They stay in the calendar, without a booking.
time|{} booked meetings do not end after they start. They stay in the calendar, without a booking.
status|{} bookings do not say how they stand. They are booked, or cancelled when the meeting is
 archived.
archived|{} bookings were of a meeting that is archived: they are cancelled here.
customer|{} bookings do not say who the customer is. They have who the meeting is with.
answer|{} answers belong to no booking or question that is here. They are in the export only.
choice|{} answers chose something of another question. They have it as text.
twice|{} bookings had the same resource more than once. It is there once, with all its places.
link|{} bookings are still to come. The link to change or cancel one in a mail that was sent before
 has an address that does not work here. Copy the new one from the booking (Link for the Customer)
 for who asks.
remind|{} bookings to come had other reminders than their type has now. Their customers are reminded
 as the type says: look at Reminders on the type.
"""
env = env(
    context={
        **env.context, "active_test": False, "tracking_disable": True, "mail_notrack": True,
        "mail_create_nosubscribe": True, "mail_create_nolog": True,
        "mail_auto_subscribe_no_notify": True, "pan_appointment_import": True,
    },
    su=True,
)  # fmt: skip
cr = env.cr
count = Counter()


def became(model):
    cr.execute(f"SELECT old, new FROM {kept.SCHEMA}.moved WHERE model = %s", (model,))
    return dict(cr.fetchall())


def by_meeting(table):
    out = {}
    for row in kept.rows(table):
        out.setdefault(row.get("calendar_event_id"), []).append(row)
    return out


def the_meetings(ids):
    """The meeting as it is in Community, and who is at it."""
    cr.execute(
        "SELECT id, start, stop, active, user_id, access_token, create_uid, create_date, "
        "write_uid, write_date FROM calendar_event WHERE id = ANY(%s)",
        (ids,),
    )
    names = [c.name for c in cr.description]
    events = {row[0]: dict(zip(names, row, strict=True)) for row in cr.fetchall()}
    # In the order they were added: who booked was there first.
    cr.execute(
        "SELECT r.calendar_event_id, r.res_partner_id FROM calendar_event_res_partner_rel r "
        "LEFT JOIN calendar_attendee a ON a.event_id = r.calendar_event_id "
        "AND a.partner_id = r.res_partner_id WHERE r.calendar_event_id = ANY(%s) "
        "GROUP BY 1, 2 ORDER BY 1, min(a.id) NULLS LAST, 2",
        (ids,),
    )
    for event, partner in cr.fetchall():
        events[event].setdefault("partners", []).append(partner)
    return events


def state_of(row, event):
    state = row.get("appointment_status")
    if state not in STATES:
        count["status"] += 1
        return "booked" if event["active"] else "cancelled"
    if not event["active"] and state in ("request", "booked"):
        count["archived"] += 1  # else a customer is reminded of what nobody sees
        return "cancelled"
    return state


def places_of(lines, resources):
    """What a booking takes of each resource, and for how many people it is."""
    taken = {}
    for line in lines:
        resource = resources.get(line.get("appointment_resource_id"))
        if resource:
            taken.setdefault(resource, []).append(line)
    count["twice"] += any(len(same) > 1 for same in taken.values())
    values = [
        {"resource_id": resource,
         "capacity_reserved": sum(x.get("capacity_reserved") or 0 for x in same),
         "capacity_used": sum(x.get("capacity_used") or 0 for x in same)}
        for resource, same in taken.items()
    ]  # fmt: skip
    return values, max(1, sum(x.get("capacity_reserved") or 0 for x in lines))


def answers_of(rows, questions, choices, asked):
    out = []
    for row in rows:
        question, text = questions.get(row.get("question_id")), row.get("value_text_box")
        if not question:
            count["answer"] += 1
            continue
        choice = choices.get(row.get("value_answer_id"))
        if choice and asked[choice].question_id.id != question:
            count["choice"] += 1
            text, choice = "\n".join(filter(None, [text, asked[choice].name])), None
        out.append((row, {"question_id": question, "value_answer_id": choice or False,
                          "value_text": text or False}))  # fmt: skip
    return out


def load(rows):
    ids = [r["id"] for r in rows]
    events = the_meetings(ids)
    types, invites = became("appointment.type"), became("appointment.invite")
    resources = became("appointment.resource")
    questions, choices = became("appointment.question"), became("appointment.answer")
    asked = {a.id: a for a in env["pan.appointment.answer"].browse(choices.values())}
    kinds = {t.id: t for t in env["pan.appointment.type"].browse(types.values())}
    lines, inputs = by_meeting("appointment_booking_line"), by_meeting("appointment_answer_input")
    bookers = kept.alive("res.partner", {r.get("appointment_booker_id") for r in rows})
    cr.execute("SELECT id, partner_id FROM res_users")
    partner_of = dict(cr.fetchall())
    tokens, todo = set(), []
    # A room that is only named on the meeting, without how much of it.
    named = kept.linked("calendar.event", "appointment_resource_ids")
    for row in rows:
        event = events.get(row["id"])
        if not event:
            continue
        kind = kinds.get(types.get(row["appointment_type_id"]))
        if not kind:
            count["type"] += 1
            continue
        if not (event["start"] and event["stop"] and event["start"] < event["stop"]):
            count["time"] += 1
            continue
        person = event["user_id"] if kind.based_on == "users" else None
        here = partner_of.get(event["user_id"])
        others = [p for p in event.get("partners", []) if p != here]
        customer = row.get("appointment_booker_id")
        if customer not in bookers:
            customer = others[0] if others else here or env.company.partner_id.id
            count["customer"] += not others
        mine = lines.get(row["id"], [])
        if not any(line.get("appointment_resource_id") for line in mine):
            mine = mine + [{"appointment_resource_id": i} for i in named.get(row["id"], [])]
        taken, places = places_of(mine, resources)
        given = answers_of(inputs.get(row["id"], []), questions, choices, asked)
        token = event["access_token"]
        if token in tokens:
            token = None
        tokens.add(token)
        values = {
            "type_id": kind.id, "state": state_of(row, event), "event_id": event["id"],
            "start": event["start"], "stop": event["stop"], "user_id": person or False,
            "partner_id": customer, "guest_ids": [(6, 0, [p for p in others if p != customer])],
            "places": places, "line_ids": [(0, 0, line) for line in taken],
            "answer_ids": [(0, 0, answer) for _row, answer in given],
            "invite_id": invites.get(row.get("appointment_invite_id"), False),
        }  # fmt: skip
        if token:
            values["token"] = token
        todo.append((row["id"], event, values, mine, [r for r, _answer in given]))
    for at in range(0, len(todo), 500):
        some = todo[at : at + 500]
        bookings = env[BOOKING].create([values for _id, _event, values, _mine, _given in some])
        env.flush_all()
        kept.stamp(bookings, [event for _id, event, *_rest in some])
        lines_now, answers_now = {}, {}
        for booking, (_id, _event, _values, mine, given) in zip(bookings, some, strict=True):
            there = {line.resource_id.id: line.id for line in booking.line_ids}
            seen = set()
            for line in mine:
                new = there.get(resources.get(line.get("appointment_resource_id")))
                if new and new not in seen and line.get("id"):
                    seen.add(new)
                    lines_now[line["id"]] = new
            new = env["pan.appointment.answer.input"].search(
                [("booking_id", "=", booking.id)], order="id"
            )
            answers_now |= dict(zip([r["id"] for r in given], new.ids, strict=True))
            kept.carried("appointment_booking_line", [x["id"] for x in mine if x.get("id")])
        kept.moved("appointment.booking.line", "pan.appointment.booking.line", lines_now)
        kept.moved("appointment.answer.input", "pan.appointment.answer.input", answers_now)
        kept.carried("appointment_answer_input", list(answers_now))
        kept.carried("calendar_event", [event for event, *_rest in some])
        count["done"] += len(some)
        env.invalidate_all()
    coming()


def coming():
    """What can still be changed, or is still to be told."""
    cr.execute(
        "SELECT b.id FROM pan_appointment_booking b WHERE b.start > now() AT TIME ZONE 'UTC' "
        "AND b.state IN ('request', 'booked')"
    )
    bookings = env[BOOKING].browse([i for (i,) in cr.fetchall()])
    count["link"] = len(bookings)
    for booking in bookings:
        own = booking.event_id.alarm_ids.filtered(lambda a: a.alarm_type != "notification")
        theirs = booking.type_id.reminder_ids.filtered(lambda a: a.alarm_type != "notification")
        count["remind"] += own != theirs


cr.execute("SELECT 1 FROM pan_appointment_booking WHERE event_id IS NOT NULL LIMIT 1")
done = cr.fetchone()
if not done and "appointment_type_id" in kept.columns("calendar_event"):
    booked = kept.select("calendar_event", "appointment_type_id IS NOT NULL")
    if booked:
        load(booked)
    kept.unplaced("calendar_event", MEETING.split(), "Appointments: a booking")
    kept.unplaced("appointment_booking_line", LINE.split(), "Appointments: a booked resource")
    kept.unplaced("appointment_answer_input", ANSWER.split(), "Appointments: an answer")
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(f"Appointments: {text.format(count[key])}")
