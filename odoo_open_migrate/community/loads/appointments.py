"""Enterprise Appointments into Open Appointments (`pan_appointments`): what can be booked.

    appointment_resource     pan.appointment.resource, on the same resource of Odoo
    appointment_question,    pan.appointment.question and its choices
    appointment_answer
    appointment_type         pan.appointment.type, published as it was, with its pictures,
                             messages, followers and activities
    appointment_slot         pan.appointment.slot
    appointment_invite       pan.appointment.invite with its code: /book/<code> is the same address
    calendar_alarm           which reminders a new type gets

appointment_bookings.py, after this one, brings the bookings: the meetings themselves are
Community's and stay as they are. Nobody gets a mail.
"""

import re
from collections import Counter

import pytz
from odoo.exceptions import ValidationError
from psycopg2.errors import UniqueViolation

RIGHTS = {  # Enterprise's group: ours. The strongest first, it holds the other.
    "appointment.group_appointment_manager": "pan_appointments.group_manager",
    "appointment.group_appointment_user": "pan_appointments.group_user",
}
TYPE = "pan.appointment.type"
LOG = "id create_uid create_date write_uid write_date"
SAME = """min_schedule_hours max_schedule_days min_cancellation_hours start_datetime end_datetime
    allow_guests hide_duration hide_timezone show_avatars manage_capacity auto_confirm sequence
    user_capacity"""
TYPE_COLUMNS = f"""name active category is_published message_intro message_confirmation location_id
    appointment_duration slot_creation_interval appointment_tz schedule_based_on is_auto_assign
    is_date_first event_videocall_source manual_confirmation_percentage booked_mail_template_id
    canceled_mail_template_id message_main_attachment_id max_bookings {SAME}"""
KNOWN = {
    "appointment_type": TYPE_COLUMNS,
    "appointment_slot": """appointment_type_id allday start_hour end_hour start_datetime
        end_datetime weekday slot_type""",
    "appointment_question": """name active sequence placeholder question_type question_required
        extra_comment is_default is_reusable""",
    "appointment_answer": "name question_id sequence",
    "appointment_resource": """name active sequence description capacity shareable company_id
        resource_id resource_calendar_id""",
    "appointment_invite": """short_code access_token resources_choice identical_config_id
        appointment_type_count""",
}
SYSTEM = "base.group_system"
NOTES = """
zone|{} types had no time zone that can be. They have that of the company.
number|{} numbers on types cannot be here (no duration, starts closer than 5 minutes, no places,
 a part above 100%). They have the nearest that can be.
period|{} types were for a period without a start or an end. They are archived.
assign|{} types do not say who is chosen for a booking. Here that goes automatically: look at
 Assign on the type.
video|{} types had another video call than Odoo's own. Here they have none.
mail|{} types had mails of their own about a booking. The templates are still in Odoo, for another
 kind of record: customers get the standard mails of Appointments, change those there.
standard|The mails to a customer (booked, moved, cancelled, reminder) are those of Open
 Appointments from now on.
hours|{} opening hours have no time from and to that can be. They are in the export only.
only|{} opening hours were only for people or resources that are gone. They are in the export only.
choices|{} questions had to be chosen from a list without choices. They ask for a text now.
code|{} links to book have a code that cannot be here. They stop working: share the type again.
empty|{} links to book were to no type in particular. They stop working: share the types again.
nobody|{} links to book were for people or resources the type does not have (any more), or have the
 code of another link. They stop working: share the type again.
rights|{} people had a right on Appointments and may not change contacts. The right on Appointments
 includes that here, so they did not get it: give it on the user who should have both.
most|{} types had a maximum number of bookings (max_bookings). What it limits is not certain, so it
 is not here: look at Open Bookings per Customer and Places per Person on the type.
page|{} appointment types were published. Their page has another address now: /appointments, and
 /appointments and a number for one type. Change links on your website and in mails to the old
 pages; links that were shared with a code (/book/...) go on working.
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


def create(model, table, rows, values, chatter=False):
    """Records with the dates and authors they had: {old id: new id}."""
    records = env[model].create([values(row) for row in rows])
    kept.stamp(records, rows)
    kept.carried(table, [row["id"] for row in rows])
    ids = {row["id"]: record.id for row, record in zip(rows, records, strict=True)}
    (kept.chatter if chatter else kept.moved)(table.replace("_", "."), model, ids)
    return ids


def links(model, name, there):
    """A many2many of the backup, with what its records are now. `there`: {old: new}, or the
    model of Community's own they are of."""
    pairs = kept.linked(model, name)
    if isinstance(there, str):
        alive = kept.alive(there, {i for ids in pairs.values() for i in ids})
        there = {i: i for i in alive}
    return {old: [there[i] for i in ids if i in there] for old, ids in pairs.items()}


def translate(model, ids, rows, *names):
    for row in rows:
        record = env[model].browse(ids[row["id"]])
        for name in names:
            kept.translate(record, name, row.get(name))


def load_resources():
    rows = kept.rows("appointment_resource")
    beneath = kept.alive("resource.resource", {r.get("resource_id") for r in rows})
    companies = kept.alive("res.company", {r.get("company_id") for r in rows})
    calendars = kept.alive("resource.calendar", {r.get("resource_calendar_id") for r in rows})

    def values(row):
        calendar = row.get("resource_calendar_id")
        out = {
            "name": kept.text(row["name"]) or f"Resource {row['id']}",
            "active": row.get("active") is not False, "sequence": row.get("sequence") or 0,
            "description": kept.text(row.get("description")) or False,
            "capacity": max(1, row.get("capacity") or 1), "shareable": bool(row.get("shareable")),
            "company_id": row["company_id"] if row.get("company_id") in companies else False,
            "resource_calendar_id": calendar if calendar in calendars else False,
        }  # fmt: skip
        if row.get("resource_id") in beneath:
            out["resource_id"] = row["resource_id"]
        return out

    ids = create("pan.appointment.resource", "appointment_resource", rows, values, chatter=True)
    made = env["pan.appointment.resource"].browse(ids.values()).resource_id
    made = [r.id for r in made if r.id not in beneath]
    kept.made("resource.resource", made, "a resource of appointments")
    translate("pan.appointment.resource", ids, rows, "description")
    for old, others in links("appointment.resource", "destination_resource_ids", ids).items():
        if old in ids:
            env["pan.appointment.resource"].browse(ids[old]).linked_resource_ids = [
                (6, 0, [i for i in others if i != ids[old]])
            ]
    return ids


def load_questions():
    rows, choices = kept.rows("appointment_question"), {}
    for row in kept.rows("appointment_answer", order="sequence, id"):
        choices.setdefault(row["question_id"], []).append(row)
    kinds = dict(env["pan.appointment.question"]._fields["question_type"].selection)

    def values(row):
        kind = row.get("question_type") or "char"
        if kind in ("select", "radio", "checkbox") and row["id"] not in choices:
            count["choices"] += 1
            kind = "text"
        return {
            "name": kept.text(row["name"]) or f"Question {row['id']}",
            "active": row.get("active") is not False, "sequence": row.get("sequence") or 0,
            "question_type": kind if kind in kinds else "text",
            "question_required": bool(row.get("question_required")),
            "placeholder": kept.text(row.get("placeholder")) or False,
            "extra_comment": kept.text(row.get("extra_comment")) or False,
            "is_default": bool(row.get("is_default")),
            "is_reusable": row.get("is_reusable") is not False,
            "answer_ids": [
                (0, 0, {"name": kept.text(c["name"]) or "-", "sequence": c.get("sequence") or 0})
                for c in choices.get(row["id"], [])
            ],
        }  # fmt: skip

    ids = create("pan.appointment.question", "appointment_question", rows, values)
    translate("pan.appointment.question", ids, rows, "name", "placeholder", "extra_comment")
    answers, old = {}, []
    for question, there in choices.items():
        if question in ids:
            new = env["pan.appointment.question"].browse(ids[question]).answer_ids.sorted("id")
            answers |= dict(zip([c["id"] for c in there], new.ids, strict=True))
            old += there
    translate("pan.appointment.answer", answers, old, "name")
    kept.stamp(env["pan.appointment.answer"].browse([answers[c["id"]] for c in old]), old)
    kept.moved("appointment.answer", "pan.appointment.answer", answers)
    kept.carried("appointment_answer", list(answers))
    return ids


def number(value, least, most=None, default=0):
    """The nearest number that can be."""
    value = default if value is None else value
    near = max(least, value if most is None else min(most, value))
    count["number"] += near != value
    return near


def load_types(resources, questions):
    rows, has = kept.rows("appointment_type"), kept.columns("appointment_type")
    users = links("appointment.type", "staff_user_ids", "res.users")
    of_type = {
        "resource_ids": links("appointment.type", "resource_ids", resources),
        "question_ids": links("appointment.type", "question_ids", questions),
        "country_ids": links("appointment.type", "country_ids", "res.country"),
        "reminder_ids": links("appointment.type", "reminder_ids", "calendar.alarm"),
        "user_ids": users,
    }
    places = kept.alive("res.partner", {r.get("location_id") for r in rows})
    people = kept.alive("res.users", {r.get("create_uid") for r in rows})
    templates = ("booked_mail_template_id", "canceled_mail_template_id")
    mails = kept.alive("mail.template", {r.get(c) for r in rows for c in templates})
    company = env.company
    here = company.resource_calendar_id.tz or company.partner_id.tz or "UTC"

    def values(row):
        old, tz = row["id"], row.get("appointment_tz")
        out = {name: row[name] for name in SAME.split() if row.get(name) is not None}
        out |= {name: [(6, 0, pairs.get(old, []))] for name, pairs in of_type.items()}
        if tz not in pytz.all_timezones_set:
            count["zone"] += 1
            tz = here
        category, start, end = row["category"], row.get("start_datetime"), row.get("end_datetime")
        active = row.get("active") is not False
        if category == "punctual" and not (start and end and start < end):
            count["period"] += 1
            category, active = "recurring", False
        if row.get("is_auto_assign") is None and "is_date_first" not in has:
            count["assign"] += 1
        by_hand = "time_first" if row.get("is_date_first") else "who_first"
        auto = row.get("is_auto_assign") or not {"is_auto_assign", "is_date_first"} & has
        video = row.get("event_videocall_source")
        count["video"] += video not in (None, "", "discuss")
        count["most"] += (row.get("max_bookings") or 0) > 0
        count["mail"] += any(row.get(c) in mails for c in templates)
        count["page"] += bool(active and row.get("is_published"))
        creator = row.get("create_uid")
        by = creator if creator in people and creator != 1 else False
        return out | {
            "name": kept.text(row["name"]) or f"Appointment {old}", "active": active,
            "category": category, "tz": tz, "company_id": False, "user_id": by,
            "is_published": bool(row.get("is_published")),
            "duration": number(row.get("appointment_duration"), 1 / 60, default=1),
            "interval": number(row.get("slot_creation_interval"), 5 / 60, default=1),
            "user_capacity": number(row.get("user_capacity"), 1, default=1),
            "max_schedule_days": number(row.get("max_schedule_days"), 1, default=15),
            "min_schedule_hours": number(row.get("min_schedule_hours"), 0),
            "min_cancellation_hours": number(row.get("min_cancellation_hours"), 0),
            "manual_above": number(row.get("manual_confirmation_percentage"), 0, 1, default=1),
            "based_on": row.get("schedule_based_on") or "users",
            "assign": "auto" if auto else by_hand,
            "location_id": row["location_id"] if row.get("location_id") in places else False,
            "videocall": "discuss" if video == "discuss" else False,
            "message_intro": kept.text(row.get("message_intro")) or False,
            "message_confirmation": kept.text(row.get("message_confirmation")) or False,
        }  # fmt: skip

    ids = create(TYPE, "appointment_type", rows, values, chatter=True)
    translate(TYPE, ids, rows, "name", "message_intro", "message_confirmation")
    return ids


def load_hours(types, resources):
    users = kept.linked("appointment.slot", "restrict_to_user_ids")
    rooms = kept.linked("appointment.slot", "restrict_to_resource_ids")
    here = kept.alive("res.users", {i for ids in users.values() for i in ids})
    good, values = [], {}
    for row in kept.rows("appointment_slot"):
        if row["appointment_type_id"] not in types:
            continue
        kind = row.get("slot_type") or "recurring"
        out = {
            "type_id": types[row["appointment_type_id"]], "slot_type": kind,
            "user_ids": [(6, 0, [i for i in users.get(row["id"], []) if i in here])],
            "resource_ids": [
                (6, 0, [resources[i] for i in rooms.get(row["id"], []) if i in resources])
            ],
        }  # fmt: skip
        gone = users.get(row["id"]) and not out["user_ids"][0][2]
        if gone or (rooms.get(row["id"]) and not out["resource_ids"][0][2]):
            count["only"] += 1  # without anybody it would be for everybody
            continue
        if kind == "unique":
            start, end, whole = row["start_datetime"], row["end_datetime"], bool(row["allday"])
            fits = start and end and (start < end or (whole and start == end))
            out |= {"start_datetime": start, "end_datetime": end, "allday": whole}
        else:
            start, end = row["start_hour"] or 0, row["end_hour"] or 24  # until 0:00 is midnight
            fits = row["weekday"] and 0 <= start < end <= 24
            out |= {"weekday": row["weekday"], "start_hour": start, "end_hour": end}
        if not fits:
            count["hours"] += 1
            continue
        good.append(row)
        values[row["id"]] = out
    create("pan.appointment.slot", "appointment_slot", good, lambda row: values[row["id"]])


def load_invites(types, resources):
    """The codes that were shared. One that cannot be here is named, and nothing takes its place."""
    of = links("appointment.invite", "appointment_type_ids", types)
    users = links("appointment.invite", "staff_user_ids", "res.users")
    rooms = links("appointment.invite", "resource_ids", resources)
    for row in kept.rows("appointment_invite"):
        code, choice = row.get("short_code") or "", row.get("resources_choice")
        if not re.fullmatch(r"[A-Za-z0-9_-]{3,60}", code):
            count["code"] += 1
            continue
        if not of.get(row["id"]):
            count["empty"] += 1
            continue
        who = users.get(row["id"], [])
        if choice == "current_user" and not who:
            who = sorted(kept.alive("res.users", [row.get("create_uid")]))
        some = choice in ("current_user", "specific_resources")
        values = {
            "short_code": code, "type_ids": [(6, 0, of[row["id"]])],
            "choice": "some" if some else "all", "user_ids": [(6, 0, who)],
            "resource_ids": [(6, 0, rooms.get(row["id"], []))],
        }  # fmt: skip
        if row.get("access_token"):
            values["token"] = row["access_token"]
        try:
            with cr.savepoint():
                create(
                    "pan.appointment.invite", "appointment_invite", [row], lambda _r, v=values: v
                )
        except (ValidationError, UniqueViolation):
            env.invalidate_all()
            count["nobody"] += 1


def set_reminders():
    rows = kept.rows("calendar_alarm")
    asked = [r["id"] for r in rows if r.get("default_for_new_appointment_type")]
    env["calendar.alarm"].browse(kept.alive("calendar.alarm", asked)).pan_default_reminder = True
    kept.carried("calendar_alarm", [r["id"] for r in rows])


def give_rights():
    had, refused = {}, env["res.users"]
    for row in kept.rows("res_groups_users_rel", order="uid"):
        had.setdefault(row["group_name"], set()).add(row["uid"])
    for theirs, ours in RIGHTS.items():
        group = env.ref(ours)
        users = env["res.users"].browse(sorted(kept.alive("res.users", had.get(theirs, ()))))
        users = users.filtered(lambda u, g=group: not u.share and g not in u.all_group_ids)
        # Ours holds another right, on contacts. A move gives nobody more than they had.
        more = group.all_implied_ids - group - env.ref("pan_appointments.group_user")
        may = users.filtered(lambda u, m=more: m <= u.all_group_ids or u.has_group(SYSTEM))
        refused |= users - may
        group.write({"user_ids": [(4, u.id) for u in may]})
        env.flush_all()
    count["rights"] = len(refused)


cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.moved WHERE model LIKE 'appointment.%%' LIMIT 1")
done = cr.fetchone()
if not done and any(kept.has(t) for t in KNOWN):  # all of it is there, or nothing
    resources, questions = load_resources(), load_questions()
    types = load_types(resources, questions)
    load_hours(types, resources)
    load_invites(types, resources)
    set_reminders()
    give_rights()
    count["standard"] = bool(types)
    for table, known in KNOWN.items():
        what = f"Appointments: {table.removeprefix('appointment_').replace('_', ' ')}"
        kept.unplaced(table, f"{LOG} {known}".split(), what)
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(f"Appointments: {text.format(count[key])}")
