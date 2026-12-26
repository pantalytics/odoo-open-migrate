"""Enterprise Planning into Open Planning (`pan_planning`).

    planning_role            pan.planning.role, also on the people and machines that had it
    planning_slot_template   pan.planning.template
    planning_slot            pan.planning.shift, draft or published as it was, with its hours. A
                             published one counts as told: the next Publish is silent about it.
                             One changed since is shown to employees from its `sent_` fields,
                             which are what the shift is now: Enterprise did not keep what it was
    planning_planning        pan.planning.sending: when a schedule was sent, by whom
    res_company              what employees can do with a shift, and how far ahead repeats go

planning_project.py and planning_sale.py, after this one, bring what a shift was for, and
planning_repeats.py the repeats (planning_recurrency).

Shifts go in with SQL: the app would work their hours out again and mark them as changed.
Nobody gets a mail. The links in earlier mails stop working.
"""

import re
from collections import Counter
from datetime import datetime, timedelta

import pytz
from psycopg2.extras import execute_values

ROLE, SHIFT = "pan.planning.role", "pan.planning.shift"
# What the columns of a shift became, or why they need no place: they follow from others, belong to
# the form while it is open, or are the old links.
SHIFT_COLUMNS = """id resource_id employee_id department_id user_id manager_id company_id role_id
    template_id previous_template_id recurrency_id access_token state slot_properties name
    was_copied request_to_switch publication_warning template_reset start_datetime end_datetime
    allocated_hours allocated_percentage effective_hours percentage_hours"""
LOG = "id create_uid create_date write_uid write_date"
ROLE_COLUMNS = "name color sequence active slot_properties_definition"
TEMPLATE_COLUMNS = "name role_id sequence active start_time end_time duration_days"
SENDING_COLUMNS = "company_id start_datetime end_datetime include_unassigned access_token"
# What an employee could do with a shift. Only giving one back had a number of days before.
CHANGE = {"switch": "swap", "unassign": "give_back"}
# What a shift was for: a script of its own brings it, when the module for it is here.
LINKS = {"project_id": "project.project", "task_id": "project.task",
         "sale_line_id": "sale.order.line", "sale_order_id": "sale.order"}  # fmt: skip

env = env(context={**env.context, "active_test": False, "tracking_disable": True})
cr = env.cr
count = Counter()
NOTES = """
moment|{} shifts have no start or do not end after it: they are in the export only.
nobody|{} shifts were of somebody or something that is not here: they are open shifts now.
state|{} shifts were neither draft nor published: they are drafts.
percentage|{} shifts had a percentage that cannot be (below 0 or above 1000). They have the
 nearest that can be, their hours are as they were.
named|{} shift templates had a name of their own. Here one is called after its times and role.
template|{} shift templates have no time from and to that can be. They are in the export only.
changed|{} shifts were changed after they were sent, and what was sent is not kept. Employees see
 them as they are now, and the next Publish mails that they were changed.
property|{} properties of shifts point to an app that was replaced. They are in the export only.
links|The links to a schedule in {} earlier mails stop working. Send the schedule again to who
 has no login, with a schedule link (Planning, Configuration, Settings).
user|{} people had the right User of Planning: they see their own schedule. Who plans needs the
 right Planner.
swap|{} shifts to come have a question to swap. What employees can do is in the settings of
 Planning; it starts at nothing.
months|{} companies made repeated shifts for a number of months that cannot be here. They have the
 nearest that can be: 1 to 24.
change|{} companies let employees do something with their shifts that we do not know. Here they can
 do nothing: choose it in the settings of Planning.
"""


def fetch(sql, params=()):
    cr.execute(sql, params)
    return cr.fetchall()


def fill(table, columns, rows):
    cr.execute(f"CREATE TEMP TABLE {table} ({columns}) ON COMMIT DROP")
    if rows:
        execute_values(cr._obj, f"INSERT INTO {table} VALUES %s", rows, page_size=1000)
    cr.execute(f"ANALYZE {table}")


def create(model, table, rows, values):
    """Records with the dates and authors they had: {old id: record}."""
    records = env[model].create([values(row) for row in rows])
    kept.stamp(records, rows)
    kept.carried(table, [row["id"] for row in rows])
    out = {row["id"]: record for row, record in zip(rows, records, strict=True)}
    kept.moved(table.replace("_", "."), model, {old: r.id for old, r in out.items()})
    return out


def zone(*names):
    return next((n for n in names if n in pytz.all_timezones_set), "UTC")


def local(moment, tz):
    return pytz.utc.localize(moment).astimezone(pytz.timezone(tz)).replace(tzinfo=None)


def company_tz(company):
    return zone(company.resource_calendar_id.tz, company.partner_id.tz)


# -- roles and templates ---------------------------------------------------------------------


def load_roles():
    rows, dropped = kept.rows("planning_role"), {}
    kind = kept._tables

    def values(row):
        definition = row.get("slot_properties_definition") or []
        good = [
            p for p in definition
            if not p.get("comodel")
            or (p["comodel"] in env
            and kind.get(p["comodel"].replace(".", "_"), ("", ""))[1] != "table")
        ]  # fmt: skip
        dropped[row["id"]] = [p["name"] for p in definition if p not in good]
        count["property"] += len(definition) - len(good)
        return {
            "name": kept.text(row["name"]) or f"Role {row['id']}", "color": row.get("color") or 0,
            "sequence": 10 if row.get("sequence") is None else row["sequence"],
            "active": row.get("active") is not False, "shift_properties_definition": good,
        }  # fmt: skip

    out = create(ROLE, "planning_role", rows, values)
    for row in rows:
        kept.translate(out[row["id"]], "name", row["name"])
    return out, dropped


def give_roles(roles):
    """The roles of a person or machine. The backup itself says which fields and tables pointed
    to a role, so their names are not needed here."""
    of, first = {}, {}
    employees = dict(fetch("SELECT id, resource_id FROM hr_employee"))
    resources = {r: r for (r,) in fetch("SELECT id FROM resource_resource")}
    for name, (_kept, kind) in kept._tables.items():
        if kind != "pairs":
            continue
        columns = sorted(kept.columns(name))
        role = [c for c in columns if "role" in c]
        who = [c for c in columns if "resource" in c or "employee" in c]
        if len(columns) == 2 and len(role) == len(who) == 1 and "planning" in name:
            here = employees if "employee" in who[0] else resources
            for left, right in kept.pairs(name, who[0], role[0]).items():
                if left in here:
                    of.setdefault(here[left], []).extend(right)
    for table, here in (("resource_resource", resources), ("hr_employee", employees)):
        for (column,) in fetch(
            f"SELECT name FROM {kept.SCHEMA}.fields WHERE model = %s "
            "AND relation = 'planning.role' AND ttype = 'many2one'",
            [table.replace("_", ".")],
        ):
            for row in kept.rows(table):
                if row.get(column) and row["id"] in here:
                    first.setdefault(here[row["id"]], row[column])
    for resource in of.keys() | first.keys():
        main = roles.get(first.get(resource))
        mine = {roles[r].id for r in of.get(resource, []) if r in roles}
        mine |= {main.id} if main else set()
        if mine:
            values = {"pan_role_ids": [(6, 0, sorted(mine))]}
            if main:
                values["pan_default_role_id"] = main.id
            env["resource.resource"].browse(resource).write(values)


def times(row):
    """(from, to, days) of a template, or None. Midnight as 24:00 is 0:00 of the day after."""
    start, end, days = row.get("start_time"), row.get("end_time"), row.get("duration_days") or 1
    if start is None or end is None or not 0 <= start < 24 or not 0 <= end <= 24:
        return None
    if end == 24:
        end, days = 0, days if days == 1 else days + 1
    return (start, end, days) if 1 <= days <= 366 else None


def load_templates(roles):
    rows = [r for r in kept.rows("planning_slot_template") if times(r)]
    count["template"] = len(kept.rows("planning_slot_template")) - len(rows)
    # Since 19.0 it has a name, which is its times ("7:30 - 16:00") unless somebody gave one.
    count["named"] = sum(bool(re.search(r"[^\d: -]", kept.text(r.get("name")))) for r in rows)

    def values(row):
        role, (start, end, days) = roles.get(row.get("role_id")), times(row)
        return {
            "sequence": 10 if row.get("sequence") is None else row["sequence"],
            "active": row.get("active") is not False, "role_id": role.id if role else False,
            "start_time": start, "end_time": end, "duration_days": days,
        }  # fmt: skip

    return create("pan.planning.template", "planning_slot_template", rows, values)


# -- shifts ----------------------------------------------------------------------------------


def load_shifts(roles, templates, dropped):
    columns, slots = kept.columns("planning_slot"), kept._from("planning_slot")

    def col(name, cast):
        return f's."{name}"::{cast}' if name in columns else f"NULL::{cast}"

    fill("pl_role", "old int PRIMARY KEY, new int, gone text[]",
         [(old, role.id, dropped[old]) for old, role in roles.items()])  # fmt: skip
    fill("pl_template", "old int PRIMARY KEY, new int", [(o, t.id) for o, t in templates.items()])
    # Who somebody is, by the app's own rule: the first employee of the resource.
    resources = env["resource.resource"].search([])
    people = []
    for resource in resources:
        employee = resource.employee_id[:1]
        people.append((
            resource.id, resource.company_id.id or None, resource.user_id.id or None,
            employee.id or None, employee.department_id.id or None, employee.parent_id.id or None,
        ))  # fmt: skip
    fill("pl_resource",
         "id int PRIMARY KEY, company int, usr int, employee int, department int, manager int",
         people)  # fmt: skip
    start, stop = col("start_datetime", "timestamp"), col("end_datetime", "timestamp")
    share = f"coalesce({col('allocated_percentage', 'numeric')}, 100)"
    cr.execute(
        f"""
        CREATE TEMP TABLE pl_shift ON COMMIT DROP AS
        SELECT s.id AS old, NULL::int AS new, r.id AS resource, r.usr, r.employee, r.department,
               r.manager, coalesce(c.id, r.company, %s) AS company, ro.new AS role,
               t.new AS template, {start} AS start, {stop} AS stop,
               coalesce({col("allocated_hours", "numeric")}, 0) AS hours,
               greatest(0, least(1000, {share})) AS share, {share} NOT BETWEEN 0 AND 1000 AS odd,
               {col("state", "text")} AS state, {col("name", "text")} AS note,
               {col("slot_properties", "jsonb")} - coalesce(ro.gone, '{{}}') AS properties,
               coalesce({col("request_to_switch", "bool")}, false) AS swap,
               coalesce({col("publication_warning", "bool")}, false) AS changed,
               {col("resource_id", "int")} IS NOT NULL AND r.id IS NULL AS nobody,
               cu.id AS cu, wu.id AS wu, {col("create_date", "timestamp")} AS cd,
               {col("write_date", "timestamp")} AS wd
          FROM {slots} s
          LEFT JOIN pl_resource r ON r.id = {col("resource_id", "int")}
          LEFT JOIN res_company c ON c.id = {col("company_id", "int")}
          LEFT JOIN pl_role ro ON ro.old = {col("role_id", "int")}
          LEFT JOIN pl_template t ON t.old = {col("template_id", "int")}
          LEFT JOIN res_users cu ON cu.id = {col("create_uid", "int")}
          LEFT JOIN res_users wu ON wu.id = {col("write_uid", "int")}""",
        [env.company.id],
    )
    cr.execute("DELETE FROM pl_shift WHERE (stop > start) IS NOT TRUE")
    count["moment"] = cr.rowcount
    [(count["nobody"], count["state"], count["percentage"], count["swap"])] = fetch(
        "SELECT count(*) FILTER (WHERE nobody), count(*) FILTER (WHERE "
        "coalesce(state, '') NOT IN ('draft', 'published')), count(*) FILTER (WHERE odd), "
        "count(*) FILTER (WHERE swap AND stop > now() AT TIME ZONE 'utc') FROM pl_shift"
    )
    cr.execute(
        """
        UPDATE pl_shift s SET new = n.id, state = CASE state WHEN 'published' THEN state
               ELSE 'draft' END, changed = changed AND state = 'published'
          FROM (SELECT o.old, nextval(pg_get_serial_sequence('pan_planning_shift', 'id')) AS id
                  FROM (SELECT old FROM pl_shift ORDER BY old) o) n WHERE n.old = s.old;
        ANALYZE pl_shift;
        INSERT INTO pan_planning_shift (id, resource_id, user_id, employee_id, department_id,
               manager_id, company_id, role_id, template_id, start, stop, allocated_hours,
               allocated_percentage, state, note, properties, swap_requested, to_resend,
               sent_company_id, sent_resource_id, sent_start, sent_stop, sent_role_id, sent_note,
               sent_hours, sent_properties, repeat_index, repeat_changed,
               create_uid, write_uid, create_date, write_date)
        SELECT new, resource, usr, employee, department, manager, company, role, template, start,
               stop, hours, share, state, note, properties, swap, changed,
               CASE WHEN changed THEN company END, CASE WHEN changed THEN resource END,
               CASE WHEN changed THEN start END, CASE WHEN changed THEN stop END,
               CASE WHEN changed THEN role END, CASE WHEN changed THEN note END,
               CASE WHEN changed THEN hours END, CASE WHEN changed THEN properties END,
               0, false, coalesce(cu, 1), coalesce(wu, 1),
               coalesce(cd, now() AT TIME ZONE 'utc'), coalesce(wd, now() AT TIME ZONE 'utc')
          FROM pl_shift ORDER BY old"""
    )
    [(count["changed"],)] = fetch("SELECT count(*) FROM pl_shift WHERE changed")
    cr.execute(
        f"INSERT INTO {kept.SCHEMA}.moved SELECT 'planning.slot', old, %s, new FROM pl_shift "
        "ON CONFLICT DO NOTHING",
        [SHIFT],
    )
    kept.carried("planning_slot", [i for (i,) in fetch("SELECT old FROM pl_shift")])
    linked = {kept.pointing("planning_slot", relation, name) for name, relation in LINKS.items()
              if name in env[SHIFT]._fields}  # fmt: skip
    kept.unplaced("planning_slot", linked.union(f"{LOG} {SHIFT_COLUMNS}".split()),
                  "Planning: a shift")  # fmt: skip
    env.invalidate_all()


# -- what was sent, and who may plan ---------------------------------------------------------


def load_sendings():
    rows = kept.rows("planning_planning")
    count["links"] = len({r["access_token"] for r in rows if r.get("access_token")})
    alive = kept.alive("res.company", {r.get("company_id") for r in rows})

    def values(row):
        company = env["res.company"].browse(row.get("company_id"))
        company = company if company.id in alive else env.company
        start, stop = row.get("start_datetime"), row.get("end_datetime")
        start, stop = (m and local(m, company_tz(company)) for m in (start, stop))
        if start and stop and stop > start and stop.time() == datetime.min.time():
            stop -= timedelta(seconds=1)  # up to midnight: the day before was the last
        return {"company_id": company.id, "first_day": start and start.date(),
                "last_day": stop and stop.date(),
                "include_open": bool(row.get("include_unassigned"))}  # fmt: skip

    create("pan.planning.sending", "planning_planning", rows, values)


def set_companies():
    """What the settings of Planning said, per company."""
    rows, columns = kept.rows("res_company"), kept.columns("res_company")
    alive = kept.alive("res.company", {r["id"] for r in rows})
    for row in rows:
        if row["id"] not in alive:
            continue
        values = {}
        if months := row.get("planning_generation_interval"):
            values["pan_planning_months_ahead"] = min(max(months, 1), 24)
            count["months"] += not 1 <= months <= 24
        if change := row.get("planning_employee_unavailabilities"):
            values["pan_planning_change"] = CHANGE.get(change, "no")
            count["change"] += change not in CHANGE
            days = row.get("planning_self_unassign_days_before") or 0
            values["pan_planning_change_days"] = max(days, 0) if change == "unassign" else 0
        env["res.company"].browse(row["id"]).write(values)
    if "planning_employee_unavailabilities" in columns:
        count["swap"] = 0  # they can do what they could


def give_access():
    """An administrator of Planning is one here. Everybody sees their own schedule by itself."""
    had = {}
    for row in kept.rows("res_groups_users_rel", order="uid"):
        had.setdefault(row["group_name"], set()).add(row["uid"])
    group = env.ref("pan_planning.group_manager")
    boss = had.get("planning.group_planning_manager", set())
    users = env["res.users"].browse(kept.alive("res.users", boss))
    users = users.filtered(lambda u: not u.share and group not in u.all_group_ids)
    group.write({"user_ids": [(4, u.id) for u in users]})
    rest = kept.alive("res.users", had.get("planning.group_planning_user", set()) - boss)
    count["user"] = len(env["res.users"].browse(rest).filtered("active"))


tables = ("planning_slot", "planning_role", "planning_slot_template", "planning_planning")
if any(kept.has(t) for t in tables) and not fetch(
    f"SELECT 1 FROM {kept.SCHEMA}.moved WHERE model LIKE 'planning.%%' LIMIT 1"
):  # one transaction: all of it is there, or nothing
    roles, dropped = load_roles()
    give_roles(roles)
    templates = load_templates(roles)
    env.flush_all()
    if kept.has("planning_slot"):
        load_shifts(roles, templates, dropped)
    load_sendings()
    set_companies()
    give_access()
    for table, known, what in (
        ("planning_role", ROLE_COLUMNS, "role"),
        ("planning_slot_template", TEMPLATE_COLUMNS, "shift template"),
        ("planning_planning", SENDING_COLUMNS, "sent schedule"),
    ):
        kept.unplaced(table, f"{LOG} {known}".split(), f"Planning: a {what}")
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(f"Planning: {text.format(count[key])}")
