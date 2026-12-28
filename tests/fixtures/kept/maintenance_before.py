# Maintenance of work centers as strip.sql leaves it. Every name is invented.
from datetime import datetime, timedelta

cr = env.cr
env = env(context={**env.context, "tracking_disable": True, "mail_create_nolog": True})
saw, oven = (env["mrp.workcenter"].create({"name": n}) for n in ("Saw", "Oven"))
new, busy = (
    env["maintenance.stage"].create({"name": n, "sequence": 90}) for n in ("Asked", "Busy")
)
env["maintenance.stage"].search([]).pan_confirmed = True  # as if the app had said so
blade, light = (env["maintenance.equipment"].create({"name": n}) for n in ("Blade", "Light"))
soon = datetime.now().replace(microsecond=0, minute=0) + timedelta(days=3)


def request(name, stage, start=None):
    end = start and start + timedelta(hours=4)
    return env["maintenance.request"].create(
        {"name": name, "stage_id": stage.id, "schedule_date": start, "schedule_end": end}
    )


sharpen, clean, idea, undated, plain = (
    request("Sharpen", busy, soon), request("Clean", busy, soon), request("Idea", new, soon),
    request("Undated", busy), request("Plain", busy, soon),
)  # fmt: skip
off = env["resource.calendar.leaves"].create({
    "name": "Sharpen", "resource_id": saw.resource_id.id, "time_type": "leave",
    "date_from": sharpen.schedule_date, "date_to": sharpen.schedule_end,
})  # fmt: skip
env.flush_all()


def keep(table, columns, rows, fields=()):
    cr.execute(f"CREATE TABLE oom_enterprise.e_{table} ({columns})")
    for row in rows:
        cr.execute(
            f"INSERT INTO oom_enterprise.e_{table} VALUES ({', '.join(['%s'] * len(row))})", row
        )
    cr.execute("SELECT oom_enterprise.keep(%s, 'columns')", (table,))
    for name, ttype, relation, label in fields:
        cr.execute(
            "INSERT INTO oom_enterprise.fields (model, name, ttype, relation, label, state) "
            "VALUES (%s, %s, %s, %s, %s, 'base')",
            (table.replace("_", "."), name, ttype, relation, label),
        )


keep("maintenance_equipment", "id int, workcenter_id int", [(blade.id, saw.id), (light.id, 99999)])
keep(
    "maintenance_request",
    "id int, workcenter_id int, production_id int, workorder_id int, block_workcenter bool",
    [(sharpen.id, saw.id, None, None, True), (clean.id, oven.id, None, None, True),
     (idea.id, oven.id, None, None, True), (undated.id, oven.id, None, None, True),
     (plain.id, oven.id, None, None, False)],
)  # fmt: skip
stages = env["maintenance.stage"].search([])
keep(
    "maintenance_stage", "id int, ready bool", [(s.id, s == busy) for s in stages],
    [("ready", "boolean", None, "Request Confirmed")],
)  # fmt: skip
keep(
    "resource_calendar_leaves", "id int, of_request int", [(off.id, sharpen.id)],
    [("of_request", "many2one", "maintenance.request", "Request")],
)  # fmt: skip
cr.commit()
