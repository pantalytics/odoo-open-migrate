"""Enterprise Timesheets into Open Timesheets (`pan_timesheets`).

The hours are Community's own: every line, its amount, its order item and its invoice stay as they
are. What Enterprise put beside them:

    validated                       approved. Who did it and when is not in the backup: empty
    last_validated_timesheet_date   one approved period per employee, up to that date
    timesheet_manager_id            the approver of the employee
    timesheet_mail_*                the reminders of a company, from the period that runs now
    timesheet_min_duration,         the shortest timer and what it is rounded up to, a setting of
    timesheet_rounding              the whole database there and of a company here
    timer_timer                     a running timer goes on from when it was started, one per
                                    person. A paused one, or a second one, is in the export only

Open and approved goes in with SQL: the app would refuse to approve what is of another day.
"""

from collections import Counter

REMIND = {  # Enterprise's part of the name of the field: ours
    "timesheet_mail_employee": "pan_remind_employee",
    "timesheet_mail": "pan_remind_approver",
}
SETTINGS = {  # what the key of the setting ends with: ours
    "timesheet_min_duration": "pan_timer_minimum",
    "timesheet_rounding": "pan_timer_rounding",
}
NOTES = """
approved|{} hours that were validated are approved. Who approved them, and when, is not in the
 backup.
leave|{} validated hours are of time off, which is not approved here: they stay as they are.
later|{} hours that nobody validated are of days that were closed. The days are closed here too:
 an approver opens the week first to change them.
approver|{} employees had an approver without the access right User: all timesheets, or without
 access to their company. Here the manager or an administrator approves: choose the approver again.
number|{} settings of the timer or of a reminder had a number that cannot be here. They have the
 nearest that can be.
remind|{} companies remind people of their hours. The first reminder is of the week or month that
 runs now: nobody is asked again about an earlier one.
timer|{} timers were running. They go on from when they were started, and are in the menu bar of
 who started them.
second|{} people had more than one timer running. The last one started goes on. The others are in
 the export: write those hours by hand.
paused|{} timers were paused. They are in the export with their start and pause: write those hours
 by hand.
place|{} running timers were on something that has no project here, or of somebody without an
 employee. They are in the export with their start: write those hours by hand.
"""
env = env(context={**env.context, "active_test": False, "tracking_disable": True}, su=True)
cr = env.cr
count = Counter()


def nearest(value, least, most):
    near = min(most, max(least, value))
    count["number"] += near != value
    return near


def approve():
    """Each line as it was, and the days that were closed."""
    if "validated" in kept.columns("account_analytic_line"):
        lines = [r["id"] for r in kept.select("account_analytic_line", "validated")]
        cr.execute(
            "UPDATE account_analytic_line SET pan_approval_state = 'approved' WHERE id = ANY(%s) "
            "AND pan_approval_state = 'open' AND project_id IS NOT NULL",
            (lines,),
        )
        count["approved"] = cr.rowcount
        cr.execute(
            "SELECT count(*) FROM account_analytic_line WHERE id = ANY(%s) "
            "AND pan_approval_state = 'time_off'",
            (lines,),
        )
        count["leave"] = cr.fetchone()[0]
        kept.carried("account_analytic_line", kept.alive("account.analytic.line", lines))
    done = env["pan.timesheet.approval"].search([]).employee_id.ids
    for row in employees("last_validated_timesheet_date"):
        if row["id"] in done:
            continue
        until = row["last_validated_timesheet_date"]
        cr.execute(
            "SELECT least(min(l.date), %s, e.create_date::date), count(l.id) FILTER "
            "(WHERE l.pan_approval_state = 'open') FROM hr_employee e "
            "LEFT JOIN account_analytic_line l ON l.employee_id = e.id AND l.date <= %s "
            "AND l.project_id IS NOT NULL WHERE e.id = %s GROUP BY e.create_date",
            (until, until, row["id"]),
        )
        first, still_open = cr.fetchone()
        count["later"] += still_open
        env["pan.timesheet.approval"].create(
            {"employee_id": row["id"], "date_from": first, "date_to": until}
        )
        kept.carried("hr_employee", [row["id"]])


def employees(column):
    rows = [r for r in kept.rows("hr_employee") if r.get(column)]
    alive = kept.alive("hr.employee", {r["id"] for r in rows})
    return [r for r in rows if r["id"] in alive]


def set_approvers():
    rows = employees("timesheet_manager_id")
    users = kept.alive("res.users", {r["timesheet_manager_id"] for r in rows})
    for row in rows:
        employee = env["hr.employee"].browse(row["id"])
        user = env["res.users"].browse(row["timesheet_manager_id"])
        if (
            user.id in users
            and user.has_group("hr_timesheet.group_hr_timesheet_approver")
            and employee.company_id in user.company_ids
        ):
            employee.pan_timesheet_approver_id = user
            kept.carried("hr_employee", [row["id"]])
        else:
            count["approver"] += 1


def set_companies():
    values = {}
    for ending, ours in SETTINGS.items():
        found = env["ir.config_parameter"].search([("key", "=like", f"%{ending}")])
        if len(found) == 1 and (found.value or "").isdigit():
            values[ours] = nearest(int(found.value), 0, 480)
    companies = env["res.company"].search([])
    if values:
        companies.write(values)
    for row in kept.rows("res_company"):
        company = companies.filtered(lambda c, i=row["id"]: c.id == i)
        for theirs, ours in REMIND.items():
            if not company or not row.get(f"{theirs}_allow"):
                continue
            values = {ours: True}
            if row.get(f"{theirs}_interval") in ("weeks", "months"):
                values[f"{ours}_interval"] = row[f"{theirs}_interval"]
            if row.get(f"{theirs}_delay") is not None:
                values[f"{ours}_delay"] = nearest(row[f"{theirs}_delay"], 1, 28)
            company.write(values)
            count["remind"] += 1


def place_of(timer, now):
    """The project, task and description of what the timer ran on, as it is here."""
    model, record = now.get((timer.get("res_model"), timer.get("res_id")), (None, None))
    if not model:
        return None
    record = env[model].browse(record)
    task = record if model == "project.task" else getattr(record, "task_id", env["project.task"])
    project = task.project_id or getattr(record, "project_id", env["project.project"])
    name = record.name if model == "account.analytic.line" and record.name != "/" else False
    return project and {"project_id": project.id, "task_id": task.id, "name": name}


def start_timers():
    rows = [r for r in kept.todo("timer_timer") if r.get("timer_start")]
    paused = [r for r in rows if r.get("timer_pause")]
    count["paused"] = len(paused)
    running = sorted((r for r in rows if r not in paused), key=lambda r: r["timer_start"])
    now = kept.now((r.get("res_model"), r.get("res_id")) for r in running)
    users = kept.alive("res.users", {r.get("user_id") for r in running})
    of = {user: [] for user in env["pan.timesheet.timer"].search([]).user_id}
    for row in reversed(running):
        user = env["res.users"].browse(row["user_id"] if row.get("user_id") in users else [])
        place = place_of(row, now)
        if not place or not user:
            count["place"] += 1
            continue
        if user in of:
            count["second"] += len(of[user]) == 1
            of[user].append(row)
            continue
        project = env["project.project"].browse(place["project_id"])
        people = user.employee_ids.filtered("active")
        employee = people.filtered(lambda e, p=project: e.company_id == p.company_id) or people
        if not employee:
            count["place"] += 1
            continue
        of[user] = [row]
        started = row["timer_start"].replace(microsecond=0)
        timer = env["pan.timesheet.timer"].create(
            {"user_id": user.id, "employee_id": employee[0].id, "started_on": started, **place}
        )
        kept.moved("timer.timer", "pan.timesheet.timer", {row["id"]: timer.id})
        kept.carried("timer_timer", [row["id"]])
        count["timer"] += 1


approve()
set_approvers()
set_companies()
start_timers()
for entry in NOTES.replace("\n ", " ").strip().splitlines():
    key, text = entry.split("|")
    if count[key]:
        kept.note(f"Timesheets: {text.format(count[key])}")
