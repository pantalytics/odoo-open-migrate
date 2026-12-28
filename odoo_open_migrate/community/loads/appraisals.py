"""Appraisals into Open HR (`pan_appraisals`).

    the appraisal              hr.appraisal, straight into its table; `_pan_take_over` then moves
                               the three texts to where only their readers get them
    the final rating           a row of pan.appraisal.text, on the scale of the backup
    goals                      pan.appraisal.goal
    messages and notes         not carried: here whoever opens an appraisal reads them, the
                               employee too, and which of them they could read is not in the backup

The columns are found by shape (shape.py). A text whose switch "shared" was not found is loaded as
not shared: that only ever hides it.
"""

import re

from odoo import fields

env = env(context={**env.context, "active_test": False, "tracking_disable": True}, su=True)
cr = env.cr
WHAT = "Appraisals"
direct = Direct(kept, WHAT, "")
STATE = {
    "cancelled": ("cancel",),
    "1_new": ("new", "not confirmed", "draft"),
    "3_done": ("done",),
    "2_pending": ("pending", "confirmed"),
}
STEPS = (0, 25, 50, 75, 100)


def text_files(old, new, *bodies):
    """The pictures inside a text go along, only the ones that hung on this appraisal."""
    ids = {int(i) for b in bodies for i in re.findall(r"/web/(?:image|content)/(\d+)", b or "")}
    if ids:
        cr.execute(
            "UPDATE ir_attachment SET res_model = 'hr.appraisal', res_id = %s, access_token = NULL,"
            " public = false WHERE id = ANY(%s) AND res_model = %s AND res_id = %s",
            (new, sorted(ids), f"oom:{shape.model}", old),
        )


def scale():
    """{old id: the rating here}: the backup's own scale."""
    table = c["rating"] and dict_of(shape)[c["rating"]].replace(".", "_")
    if not table or not kept.has(table):
        return {}
    notes = Shape(table, "Evaluation scale")
    name = notes.column(("char", "text"), "Name", "Evaluation", "Rating", "Appraisal Note")
    rows = kept.todo(table)
    if not name:
        kept.note("Evaluation scale: its names were not recognised. It is in the export only.")
        return {}
    ids = {}
    for row in direct.in_order(rows):
        rating = env["pan.appraisal.rating"].create({
            "name": kept.text(row[name]) or "-", "sequence": row.get("sequence") or 10,
            "active": row.get("active") is not False,
        })  # fmt: skip
        kept.translate(rating, "name", row[name])
        ids[row["id"]] = rating.id
    kept.moved(notes.model, "pan.appraisal.rating", ids)
    kept.carried(table, ids)
    return {**direct.map(notes.model), **ids}


def dict_of(table):
    return {name: relation for name, _type, relation, _label in table.fields}


def appraisers(rows, employees):
    """{appraisal: the people who appraise}."""
    pairs = kept.many(shape.model, "hr.employee")
    out = {row["id"]: [e for e in pairs.get(row["id"], []) if e in employees] for row in rows}
    if not any(out.values()) and rows:
        # Not the manager of the employee instead: they would read notes that were not theirs.
        kept.note(f"{WHAT}: who the appraisers were was not recognised. Until HR adds them, only "
                  "HR and the employee see an appraisal.")  # fmt: skip
    return out


def load(rows):
    employees = kept.alive("hr.employee", env["hr.employee"].search([]).ids)
    here = [r for r in rows if r[c["employee"]] in employees]
    if len(here) < len(rows):
        kept.note(f"{WHAT}: {len(rows) - len(here)} are of nobody here. They are in the export.")
    ratings, managers, odd = scale(), appraisers(here, employees), 0
    values = []
    for row in here:
        state = one_of(row.get(c["state"]), STATE)
        odd += state is None
        day = row.get(c["day"]) or fields.Date.to_date(row.get("create_date")) or "2000-01-01"
        values.append({
            "employee_id": row[c["employee"]], "date_close": day,
            "state": "1_new" if state in (None, "cancelled") else state,
            "active": row.get("active") is not False and state != "cancelled",
            "visibility": "all",
            "employee_feedback": row.get(c["employee_text"]),
            "manager_feedback": row.get(c["manager_text"]), "note": row.get(c["private"]),
            "employee_feedback_published": bool(c["employee_shared"] and row[c["employee_shared"]]),
            "manager_feedback_published": bool(c["manager_shared"] and row[c["manager_shared"]]),
            **direct.log(row),
        })  # fmt: skip
    ids = dict(zip([r["id"] for r in here], direct.insert("hr_appraisal", values), strict=True))
    pairs = {(ids[a], m) for a, ms in managers.items() for m in ms}
    direct.link("hr.appraisal", "manager_ids", pairs)
    direct.insert("pan_appraisal_text", [
        {"appraisal_id": ids[r["id"]], "kind": "rating", "version": 1,
         "rating_id": ratings[r[c["rating"]]]}
        for r in here if c["rating"] and r[c["rating"]] in ratings
    ])  # fmt: skip
    for row in here:
        text_files(row["id"], ids[row["id"]], *(row.get(c[t]) for t in TEXTS if c[t]))
    if odd:
        kept.note(f"{WHAT}: {odd} have a status we do not know. They are to confirm here.")
    kept.moved(shape.model, "hr.appraisal", ids)
    kept.carried(shape.table, ids)
    cr.execute("SELECT count(*) FROM mail_message WHERE model = %s", (f"oom:{shape.model}",))
    [said] = cr.fetchone()
    if said and ids:
        kept.note(f"{WHAT}: {said} messages and notes were not carried, because the employee could "
                  "read them here. They are in the export only.")  # fmt: skip


def goals():
    table = Shape.find(
        "hr_appraisal", "hr.employee", what="Goals", own=(("Deadline",), ("Progress",))
    )
    if not table:
        return
    g = table.ask(
        name=(("char", "text"), ("Goal", "Name", "Title"), None),
        employee=("many2one", ("Employee",), "hr.employee"),
        deadline=("date", ("Deadline",), None),
        progress=(("selection", "integer", "float"), ("Progress",), None),
    )
    about = table.column(("html", "text"), "Description")
    if not g["name"] or not g["employee"]:
        # Older versions give a goal to several people: an own goal for each would be a guess.
        return
    table.rest()
    rows = kept.todo(table.table)
    people = kept.alive("hr.employee", {r[g["employee"]] for r in rows})
    rows = [r for r in rows if r[g["employee"]] in people]
    values = []
    for row in rows:
        digits = re.sub(r"\D", "", str(row.get(g["progress"]) or "").split(".")[0])
        done = min(int(digits or 0), 100)
        values.append({
            "name": kept.text(row[g["name"]]) or "-", "employee_id": row[g["employee"]],
            "deadline": row.get(g["deadline"]), "active": row.get("active") is not False,
            "progress": str(max(s for s in STEPS if s <= done)),
            "description": row.get(about) if about else None, **direct.log(row),
        })  # fmt: skip
    ids = dict(
        zip([r["id"] for r in rows], direct.insert("pan_appraisal_goal", values), strict=True)
    )
    kept.moved(table.model, "pan.appraisal.goal", ids)
    kept.carried(table.table, ids)


TEXTS = ("employee_text", "manager_text", "private")
shape = Shape.find("hr_appraisal", "hr.employee", what=WHAT, own=(("Private Note",),))
if shape:
    c = shape.ask(
        employee=("many2one", ("Employee",), "hr.employee"),
        day=(("date", "datetime"), ("Appraisal Date",), None),
        state=("selection", ("Status", "State"), None),
        employee_text=("html", ("Employee's Feedback", "Employee Feedback"), None),
        manager_text=("html", ("Manager's Feedback", "Manager Feedback"), None),
        private=("html", ("Private Note",), None),
        employee_shared=("boolean", ("Employee Feedback Published",), None),
        manager_shared=("boolean", ("Manager Feedback Published",), None),
        rating=("many2one", ("Final Rating",), None),
    )
    if c["employee"]:
        load(kept.todo(shape.table))
        shape.rest()
elif kept.has("hr_appraisal"):
    kept.note(f"{WHAT}: their table was not recognised. They are in the export only.")
goals()
env["hr.appraisal"]._pan_take_over()
