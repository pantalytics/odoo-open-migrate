"""Enterprise Field Service into Open Field Service (`pan_field_service`, on OCA `fieldservice`).

In Enterprise a field service job is a `project.task` in a project with `is_fsm`. The task is
Community's own, so it is still there after the move, with its messages, files, activities,
hours and sales order. What it lost is what a technician works with: the planned time, the
signature and the screen on a phone. Here a job is a work order (`fsm.order`). So every such
task gets one work order that points back to it, open and closed ones alike. The task is not
changed: the past stays on it, and the next visit is a work order.

    project with is_fsm            fsm.team with its name (and `project_id`, see below)
    its tasks                      fsm.order: title, description, company, tags, priority,
                                   worked on (state), dates and authors. Source: the task
    planned_date_begin and the     scheduled start and end; a deadline without a start is the
    task's deadline                latest date asked for
    customer of the task           fsm.location on that same contact, one per contact
    assignees                      fsm.person per user: the first is Assigned To, all are workers.
                                   They get the access right Technician
    Field Service's own rights     Administrator is Manager here, User is User
    signature, name and date       the order's signature, signed by and signed on
    worksheet                      worksheets.py, after this one
    timesheet lines of the task    also linked to the order (`pan_fsm_order_id`)

Install OCA `fieldservice_project` too: the order then has a link to its project and task, and
time booked on an order goes to that project. Without it the source is only stored.

An archived task that was never finished is Cancelled: nobody saw it as work any more.

Not carried: hours are not put in Time worked, because Create invoice bills that field and the
sales order of the task may have billed them already; the report says so. Messages and files are
not copied, they are on the task. Products that make a task when sold still make a task.
Routes have no place here. The timer that runs at the time of the backup goes to Open Timesheets
(timesheets.py); without it the report counts those timers.

Where the names come from: the planned dates are in every Enterprise database with Project. The
names of industry_fsm's own fields (is_fsm, fsm_done, worksheet_*) were not checked against a live
database: each is read only when it is there, and a backup without `is_fsm` gets a note, not a
guess.
"""

from collections import Counter

from odoo import fields
from psycopg2.extras import execute_values

RIGHTS = {  # Enterprise's group: OCA's. The strongest first, it holds the other.
    "industry_fsm.group_fsm_manager": "fieldservice.group_fsm_manager",
    "industry_fsm.group_fsm_user": "fieldservice.group_fsm_user",
}
quiet = "tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack no_reset_password"
quiet += " mail_auto_subscribe_no_notify"
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
Order = env["fsm.order"]
SIGNATURE = ("worksheet_signature", "fsm_signature", "signature")
NAMED = """id is_fsm planned_date_begin planned_date_start planned_date_end fsm_done
    worksheet_template_id worksheet_signature worksheet_signed_by worksheet_signed_on"""


def fsm_tasks():
    """{project id: name} and the tasks in them, as {id: task's own columns}."""
    projects = [r["id"] for r in kept.rows("project_project") if r.get("is_fsm")]
    projects = env["project.project"].browse(sorted(kept.alive("project.project", projects)))
    if not projects:
        return projects, []
    template = "AND NOT coalesce(is_template, false)"
    if "is_template" not in env["project.task"]._fields:
        template = ""
    cr.execute(
        f"SELECT * FROM project_task WHERE project_id = ANY(%s) {template} ORDER BY id",
        (projects.ids,),
    )
    names = [c.name for c in cr.description]
    tasks = [dict(zip(names, row, strict=True)) for row in cr.fetchall()]
    hidden = set(projects.filtered(lambda p: not p.active).ids)
    for task in tasks:
        task["archived"] = not task["active"] or task["project_id"] in hidden
    cr.execute("SELECT pan_source_id FROM fsm_order WHERE pan_source_model = 'project.task'")
    done = {i for (i,) in cr.fetchall()}
    return projects, [t for t in tasks if t["id"] not in done]


def give_rights():
    """Who was field service manager or user in Enterprise is that here too."""
    had = {}
    for row in kept.rows("res_groups_users_rel", order="uid"):
        had.setdefault(row.get("group_name"), set()).add(row["uid"])
    new = False
    for theirs, ours in RIGHTS.items():
        group = env.ref(ours)
        users = env["res.users"].browse(sorted(kept.alive("res.users", had.get(theirs, ()))))
        users = users.filtered(lambda u, g=group: not u.share and g not in u.all_group_ids)
        group.write({"user_ids": [(4, u.id) for u in users]})
        env.flush_all()
        new = new or bool(users)
    if new:
        kept.note("Field Service administrators are Manager now, users are User: they open and "
                  "change every work order. To make and plan new ones a user needs the access "
                  "right Dispatcher, in Settings, Users.")  # fmt: skip


def make_teams(projects):
    """One team per project. The installed team takes the first project, when it is unused."""
    Team, out = env["fsm.team"], {}
    spare = env.ref("fieldservice.fsm_team_default", raise_if_not_found=False)
    if not spare or spare.order_ids:
        spare = Team
    for project in projects:
        company = project.company_id or env.company
        name = project.name
        if Team.search_count([("name", "=", name), ("company_id", "!=", company.id)]):
            name = f"{name} ({company.name})"  # a team's name is unique over all companies
        team = Team.search([("name", "=", name), ("company_id", "=", company.id)], limit=1)
        if not team and spare and spare.company_id == company:
            team, spare = spare, Team
            team.name = name
        team = team or Team.create({"name": name, "company_id": company.id})
        if "project_id" in Team._fields and not team.project_id:
            team.project_id = project
        out[project.id] = team.id
    return out


def make_locations(tasks):
    """{contact: location}. A contact stays the type it was (OCA makes it a Location)."""
    for task in tasks:
        if not task["partner_id"]:
            company = env["res.company"].browse(task.get("company_id") or env.company.id)
            task["partner_id"] = company.partner_id.id
            kept.note("Jobs without a customer are at your own company's address.")
    partners = env["res.partner"].browse(sorted({t["partner_id"] for t in tasks}))
    types = {p.id: p.type for p in partners}
    known = {r.partner_id.id: r.id for r in env["fsm.location"].search([])}
    missing = partners.filtered(lambda p: p.id not in known)
    for at in range(0, len(missing), 500):
        some = missing[at : at + 500]
        made = env["fsm.location"].create([
            {"partner_id": p.id, "owner_id": p.commercial_partner_id.id, "contact_id": p.id}
            for p in some
        ])  # fmt: skip
        known.update(zip(some.ids, made.ids, strict=True))
    env.flush_all()
    if types:
        rows = [(i, kind) for i, kind in types.items() if i in missing._ids]
        update(
            "UPDATE res_partner p SET type = v.b FROM (VALUES %s) v(a, b) WHERE p.id = v.a", rows
        )
    env.invalidate_all()
    return known


def update(sql, rows):
    if rows:
        execute_values(cr._obj, sql, rows, page_size=1000)


def make_workers(tasks):
    """{task: [workers]}, and the access right to open their own orders."""
    cr.execute(
        "SELECT r.task_id, r.user_id, u.partner_id FROM project_task_user_rel r "
        "JOIN res_users u ON u.id = r.user_id WHERE r.task_id = ANY(%s) ORDER BY 1, 2",
        ([t["id"] for t in tasks],),
    )
    rows = cr.fetchall()
    known = {p.partner_id.id: p.id for p in env["fsm.person"].search([])}
    for partner in sorted({p for _t, _u, p in rows} - set(known)):
        known[partner] = env["fsm.person"].create({"partner_id": partner}).id
    out = {}
    for task, _user, partner in rows:
        out.setdefault(task, []).append(known[partner])
    new = False
    for user in env["res.users"].browse(sorted({u for _t, u, _p in rows})):
        if user.active and not user.share:
            before = user.all_group_ids
            env["fsm.person"]._pan_grant_technician(user)  # nothing for who is User or Manager
            new = new or user.all_group_ids != before
    if new:
        kept.note("Assignees of a job without field service rights got the access right "
                  "Technician: they see their own work orders.")  # fmt: skip
    return out


def make_tags(tasks):
    """The tags of the tasks, by name."""
    cr.execute(
        "SELECT project_task_id, project_tags_id FROM project_tags_project_task_rel "
        "WHERE project_task_id = ANY(%s)",
        ([t["id"] for t in tasks],),
    )
    rows = cr.fetchall()
    Tag, new, out = env["fsm.tag"], {}, {}
    for tag in env["project.tags"].browse({tag for _t, tag in rows}):
        found = Tag.search([("name", "=", tag.name)], limit=1)
        new[tag.id] = (found or Tag.create({"name": tag.name, "color": tag.color})).id
    for task, tag in rows:
        out.setdefault(task, []).append(new[tag])
    return out


def signatures(tasks, extra):
    """{task: image}: a file on the task that no field of Community's shows any more."""
    ids = [t["id"] for t in tasks if extra.get(t["id"], {}).get("worksheet_signed_by")]
    files = env["ir.attachment"].sudo().search(
        [("res_model", "=", "project.task"), ("res_field", "in", SIGNATURE), ("res_id", "in", ids)]
    )  # fmt: skip
    return {f.res_id: f for f in files}


def stage_of(task, extra, workers):
    """Closed and cancelled are certain; an open job is as far as its plan says."""
    ref = env.ref
    state = task.get("state") or ""
    if state.endswith("canceled"):
        return ref("fieldservice.fsm_stage_cancelled").id
    if state.endswith("done") or extra.get("fsm_done"):
        return ref("fieldservice.fsm_stage_completed").id
    if task["archived"]:
        return ref("fieldservice.fsm_stage_cancelled").id
    if (task.get("effective_hours") or 0) > 0:
        return ref("pan_field_service.fsm_stage_in_progress").id
    if workers and extra.get("planned_date_begin"):
        return ref("pan_field_service.fsm_stage_scheduled").id
    return ref("fieldservice.fsm_stage_new").id


def planned_from(tasks, extra):
    """{task: the ticket it was planned from}, for OCA helpdesk_mgmt_fieldservice (helpdesk_fsm).
    That column has its place then, so it goes from `extra`, whose rest the report names."""
    asked = {
        t["id"]: ("helpdesk.ticket", extra.get(t["id"], {}).get("helpdesk_ticket_id"))
        for t in tasks
    }
    tickets = kept.now(asked.values())
    found = {task: tickets[ref][1] for task, ref in asked.items() if ref in tickets}
    for task in found:
        extra[task] = {k: v for k, v in extra[task].items() if k != "helpdesk_ticket_id"}
    return found


def make_orders(tasks, extra, teams):
    locations, workers, tags = make_locations(tasks), make_workers(tasks), make_tags(tasks)
    signed = signatures(tasks, extra)
    link = {"project_id", "project_task_id"} <= set(Order._fields)
    if not link:
        kept.note("Install OCA fieldservice_project to go from a work order to its task.")
    else:
        kept.note("With OCA fieldservice_project every internal user can read the work orders of "
                  "their company. A technician sees their own only.")  # fmt: skip
    company, out = env.company.id, {}
    on_ticket = planned_from(tasks, extra) if "ticket_id" in Order._fields else {}

    def order(task):
        more, people = extra.get(task["id"], {}), workers.get(task["id"], [])
        start = more.get("planned_date_begin") or more.get("planned_date_start")
        end = more.get("planned_date_end") or task.get("date_deadline")
        if start and (not end or fields.Datetime.to_datetime(end) < start):
            end = start
        values = {
            "pan_title": task["name"], "description": task.get("description"),
            "pan_source_model": "project.task", "pan_source_id": task["id"],
            "location_id": locations[task["partner_id"]], "team_id": teams[task["project_id"]],
            "company_id": task.get("company_id") or company, "color": task.get("color") or 0,
            "person_id": people[0] if people else False, "person_ids": [(6, 0, people)],
            "tag_ids": [(6, 0, tags.get(task["id"], []))],
            "priority": task["priority"] if task.get("priority") in ("1", "2", "3") else "0",
            "stage_id": stage_of(task, more, people),
            "request_early": task["create_date"], "scheduled_date_start": start or False,
            "request_late": fields.Datetime.to_datetime(task.get("date_deadline") or end) or False,
        }  # fmt: skip
        if start:
            values["scheduled_date_end"] = end
        if link:
            values |= {"project_id": task["project_id"], "project_task_id": task["id"]}
        if task["id"] in on_ticket:
            values["ticket_id"] = on_ticket[task["id"]]
        if more.get("worksheet_signed_by"):
            values["signed_by"] = more["worksheet_signed_by"]
            values["signed_on"] = more.get("worksheet_signed_on") or task.get("date_end")
            if file := signed.get(task["id"]):
                values["signature"] = file.datas
        return values

    tasks = sorted(tasks, key=lambda t: (t["create_date"], t["id"]))  # numbers in that order
    # OCA refuses a plan with a day off of anybody in it. These plans are made already.
    strict = env["res.company"].search([("fsm_order_allow_schedule_on_leave", "=", False)])
    strict.fsm_order_allow_schedule_on_leave = True
    for at in range(0, len(tasks), 500):
        some = tasks[at : at + 500]
        made = Order.create([order(t) for t in some])
        env.flush_all()
        update(
            "UPDATE fsm_order o SET create_date = v.at, write_date = v.wrote, create_uid = "
            "coalesce((SELECT id FROM res_users WHERE id = v.by), o.create_uid), date_end = "
            "v.closed::timestamp, request_late = v.late::timestamp "
            "FROM (VALUES %s) v(id, at, wrote, by, closed, late) WHERE o.id = v.id",
            [
                (o, t["create_date"], t["write_date"], t["create_uid"] or env.uid,
                 t.get("date_end"), t.get("date_deadline"))
                for o, t in zip(made.ids, some, strict=True)
            ],
        )  # fmt: skip
        out.update(zip([t["id"] for t in some], made.ids, strict=True))
        env.invalidate_all()
    strict.fsm_order_allow_schedule_on_leave = False
    cancelled = env.ref("fieldservice.fsm_stage_cancelled").id
    n = sum(
        t["archived"]
        and not (t.get("state") or "").endswith("canceled")
        and stage_of(t, extra.get(t["id"], {}), []) == cancelled
        for t in tasks
    )
    if n:
        kept.note(f"{n} archived tasks were never finished: their work orders are Cancelled.")
    return out


def link_hours(orders):
    if "account.analytic.line" in env and "task_id" in env["account.analytic.line"]._fields:
        update(
            "UPDATE account_analytic_line l SET pan_fsm_order_id = v.o FROM (VALUES %s) v(t, o) "
            "WHERE l.task_id = v.t AND l.pan_fsm_order_id IS NULL",
            list(orders.items()),
        )
        env.invalidate_all()
        if n := env["account.analytic.line"].search_count(
            [("pan_fsm_order_id", "in", [*orders.values()])]
        ):
            kept.note(f"{n} timesheet lines from before are linked to their work order, but not in "
                      "its Time worked: Create invoice does not offer them. What is still to "
                      "bill of them goes by the sales order of the task.")  # fmt: skip


def recurring_visits(tasks, orders):
    """A series of tasks that is not over goes on as a recurring visit: the app counts on from the
    last one that has a date, and its daily job makes the next."""
    series, undated = {}, 0
    for task in tasks:
        if task.get("recurring_task") and task.get("recurrence_id") and task["id"] in orders:
            series.setdefault(task["recurrence_id"], []).append(task)
    if not series:
        return
    cr.execute(
        "SELECT id, repeat_interval, repeat_unit, repeat_type, repeat_until "
        "FROM project_task_recurrence WHERE id = ANY(%s)",
        (list(series),),
    )
    going = 0
    for old, interval, unit, kind, until in cr.fetchall():
        if not any(t["state"] not in ("1_done", "1_canceled") and t["active"] for t in series[old]):
            continue  # nobody repeats it any more
        visits = Order.browse([orders[t["id"]] for t in series[old]])
        if not visits.filtered("scheduled_date_start"):
            undated += 1
            continue
        until = until if kind == "until" else None
        repeat = env["pan.fsm.repeat"].sudo().create({
            "repeat_interval": max(interval or 1, 1), "repeat_unit": unit or "week",
            "repeat_type": "until" if until else "forever", "repeat_until": until,
            "company_id": visits[-1].company_id.id, "title": visits[-1].pan_title,
            "location_id": visits[-1].location_id.id,
        })  # fmt: skip
        cr.execute("UPDATE fsm_order SET pan_repeat_id = %s WHERE id IN %s",
                   (repeat.id, tuple(visits.ids)))  # fmt: skip
        env.invalidate_all()
        repeat._pan_start_from_orders()
        going += 1
    if going:
        kept.note(f"{going} series of jobs go on as recurring visits. The task still repeats too, "
                  "when somebody closes it: switch Recurrent off on the task.")  # fmt: skip
    if undated:
        kept.note(f"{undated} series of jobs have no planned date: start them again from a work "
                  "order with a date.")  # fmt: skip


def running_timers(orders):
    """The clock that ran while the backup was made: its time is on no timesheet yet."""
    timers = [r for r in kept.rows("timer_timer") if r.get("timer_start")]
    n = sum(r.get("res_model") == "project.task" and r.get("res_id") in orders for r in timers)
    if n and "pan.timesheet.timer" not in env:  # timesheets.py lets them run
        kept.note(f"{n} timers were running on a job. That time is not carried: ask "
                  "the technicians for it.")  # fmt: skip


def main():
    give_rights()
    if "project.project" not in env:
        return
    if kept.rows("project_task") and "is_fsm" not in kept.columns("project_project"):
        kept.note("The backup does not say which projects are field service: no work orders made.")
        return
    projects, tasks = fsm_tasks()
    if not tasks:
        return
    extra = {r["id"]: r for r in kept.rows("project_task")}
    orders = make_orders(tasks, extra, make_teams(projects))
    link_hours(orders)
    recurring_visits(tasks, orders)
    running_timers(orders)
    kept.note(f"{len(orders)} field service tasks each have a work order now. The task keeps its "
              "messages, files, hours and sales order.")  # fmt: skip
    kept.note("Products that make a task in a field service project when sold still do that.")
    left = Counter(
        k
        for i in orders
        for k, v in extra.get(i, {}).items()
        if v and k not in {*NAMED.split(), *kept.own()}
    )
    for name, n in sorted(left.items()):
        kept.note(f"Field service task: the field {name} has no place here ({n} filled in).")
    kept.carried("project_task", [i for i in orders if i in extra])
    kept.carried("project_project", projects.ids)


main()
