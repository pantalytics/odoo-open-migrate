"""Enterprise's worksheets of field service into Open Field Service (`pan_field_service_worksheet`),
after field_service.py.

In Enterprise each design is a model of its own (`x_project_task_worksheet_template_<n>`), with a
field per question that somebody drew in Studio, and a filled in worksheet is a record of it. What
fields there are is read from the backup's own list of them, and their order, headings and what
is a picture or a signature from the form it had (strip.sql: `designs`, `asked`, `shown`).

    worksheet_template           pan.fsm.worksheet.template with its questions
    a record of its model        pan.fsm.worksheet on the work order of that job, with the
                                 questions as they are now and every answer
    messages and files of it     on the work order
    project_project              the worksheet a new job got: a type of work order with its name
    project_task                 a job still to do with a worksheet nobody opened has it empty

A field without a question of its kind is kept as text: the names of records, a moment on the clock
of the company, a line per line of a list. A file that is no picture is on the work order. The
worksheets of quality checks are in quality_sheets.py, those of maintenance requests have no place
here: left_behind.zip. How a design is read is in designs.py.
"""

import base64
import io
from collections import Counter

from odoo.addons.pan_field_service.models.images import printable
from odoo.addons.pan_field_service_worksheet.models.importing import IMPORT
from PIL import Image

TASK = "project.task"
SIZES = {"photo": 1920, "signature": 1024}
QUALITY = {"quality.check": "quality checks", "maintenance.request": "maintenance requests"}
KNOWN = """id create_uid create_date write_uid write_date name active sequence company_id model_id
    res_model action_id report_view_id color"""
NOTES = """
done|{} filled in worksheets are on the work order of their job, with every answer. Changing a
 worksheet template here changes nothing in them.
empty|{} jobs still to do had a worksheet that nobody opened. Their work order has it, empty.
never|{} finished jobs had a worksheet that nobody filled in. It is not on the work order.
nowhere|{} filled in worksheets are of a task that is no field service job. They are in the export
 only.
text|{} questions of a worksheet are a text now, because no question here has their kind (a moment,
 a link to a record, a list). What was filled in is there as text.
looked|{} questions of a worksheet showed a value of another record and kept none of their own. They
 are not here.
file|{} files of worksheets are with the files of the work order.
broken|{} pictures of worksheets cannot be read as a picture. They are with the files of the work
 order.
smaller|{} pictures of worksheets were larger than a picture can be here. They are on the worksheet
 at 1920 points, and as they were in the export.
who|{} signatures on worksheets do not say who signed. On an open work order somebody has to fill
 in the name.
number|{} numbers on worksheets are 0. The backup does not say whether somebody filled that in: they
 are here as 0.
company|{} worksheet templates of one company were on a job of another. They are of every company.
type|{} projects gave a new job a worksheet. Choose the type of work order with the name of the
 project, and the new work order has it.
"""
env = env(
    context={
        **env.context, "active_test": False, "tracking_disable": True, "mail_create_nolog": True,
        "mail_create_nosubscribe": True, "mail_notrack": True, "pan_worksheet_import": IMPORT,
    },
    su=True,
)  # fmt: skip
cr = env.cr
count = Counter()


# -- the templates -------------------------------------------------------------------------------


def line_of(question, at):
    if isinstance(question, str):
        return {"name": question, "question_type": "heading", "sequence": at}
    return {
        "name": label_of(question), "question_type": question["kind"], "sequence": at,
        "help": kept.text(question["help"]) or False, "required": question["required"],
    }  # fmt: skip


def load_templates(rows, designs):
    """{old id: record}, and {old id: [(question, id here)]}."""
    out, asked, companies = {}, {}, kept.alive("res.company", {r.get("company_id") for r in rows})
    for row in rows:
        questions = questions_of(designs[row["id"]])
        shown = [q for q in questions if isinstance(q, str) or (q["shown"] and q["kind"] != "file")]
        values = [
            line_of(q, at) | (
                {"option_ids": [(0, 0, {"name": name, "sequence": n})
                                for n, name in enumerate(options_of(q).values())]}
                if not isinstance(q, str) and q["kind"] == "choice" else {}
            )
            for at, q in enumerate(shown)
        ]  # fmt: skip
        count["text"] += sum(
            q["ttype"] in ("datetime", "many2one", "reference", "many2many", "one2many")
            or q["ttype"] not in (*KINDS, "binary")
            for q in shown if not isinstance(q, str)
        )  # fmt: skip
        template = env["pan.fsm.worksheet.template"].create({
            "name": kept.text(row["name"]) or f"Worksheet {row['id']}",
            "active": row.get("active") is not False,
            "sequence": 10 if row.get("sequence") is None else row["sequence"],
            "company_id": row["company_id"] if row.get("company_id") in companies else False,
            "question_ids": [(0, 0, v) for v in values],
        })  # fmt: skip
        kept.translate(template, "name", row["name"])
        made = template.question_ids.sorted("sequence")
        here = {id(q): line for q, line in zip(shown, made, strict=True)}
        for q in shown:
            if not isinstance(q, str) and not isinstance(q["label"], str):
                kept.translate(here[id(q)], "name", q["label"])
                kept.translate(here[id(q)], "help", q["help"])
        out[row["id"]] = template
        asked[row["id"]] = [(q, here[id(q)].id if id(q) in here else False) for q in questions]
    records = env["pan.fsm.worksheet.template"].browse([t.id for t in out.values()])
    kept.stamp(records, rows)
    kept.moved("worksheet.template", records._name, {i: t.id for i, t in out.items()})
    kept.carried("worksheet_template", list(out))
    return out, asked


# -- what was filled in --------------------------------------------------------------------------


def give(file, order, name=""):
    """This is a file of the work order now, as it was."""
    cr.execute(
        "UPDATE ir_attachment SET res_model = 'fsm.order', res_id = %s, res_field = NULL, "
        "name = %s WHERE id = %s",
        (order, name or file.name, file.id),
    )
    count["file"] += 1


def picture(question, file):
    """The picture as a worksheet takes it, or None when it is none."""
    try:
        data = printable(file.datas)
        size = max(Image.open(io.BytesIO(base64.b64decode(data))).size)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None, False
    return data, size > SIZES[question["kind"]]


def binary_answer(design, question, row, order, used):
    """A picture on the worksheet itself, any other file on the order with its name here."""
    file = design.files.get((row["id"], question["name"]))
    if not file:
        return {}
    called = row.get(question["filename"] or "") or label_of(question)
    if question["kind"] != "file":
        data, larger = picture(question, file)
        if data:
            count["smaller"] += larger
            if not larger:
                used.append(file.id)
            count["who"] += question["kind"] == "signature"
            return {question["kind"]: data}
        count["broken"] += 1
        count["file"] -= 1
    give(file, order, called)
    return {"question_type": "text", "value_text": called}


def answer_of(design, question, here, at, row, order, used):
    """One question as it was asked, with what was filled in. And what was chosen of a list."""
    line, kind = line_of(question, at) | {"question_id": here}, None
    if isinstance(question, str):
        return line, None
    kind, value, chosen = question["kind"], row.get(question["name"]), None
    if question["ttype"] == "binary":
        given = binary_answer(design, question, row, order, used)
        if not given and (kind == "file" or not question["shown"]):
            return None, None
        return line | given, None
    if kind == "check":
        line["value_check"] = "yes" if value else "no"
        empty = not value
    elif kind == "number":
        line |= {"value_number": value or 0, "number_filled": value is not None}
        count["number"] += value == 0
        empty = not value
    elif kind == "date":
        line["value_date"], empty = value or False, not value
    elif kind == "choice":
        options = options_of(question)
        if value and value not in options:
            options[value] = value  # one that was taken off the list since
        line["choice_ids"] = [
            (0, 0, {"name": name, "sequence": n}) for n, name in enumerate(options.values())
        ]
        chosen, empty = list(options).index(value) if value else None, not value
    else:
        text = design.text(question, row)
        line["value_text"], empty = text or False, not text
    return (None, None) if empty and not question["shown"] else (line, chosen)


def load_sheets(design, link, template, asked, orders):
    """The filled in worksheets of one template."""
    Sheet, made = env["pan.fsm.worksheet"], {}
    todo = [(r, orders[r[link]]) for r in design.rows if r.get(link) in orders]
    count["nowhere"] += len(design.rows) - len(todo)
    for row, order in todo:
        used, lines, chosen = [], [], {}
        for at, (question, here) in enumerate(asked):
            line, choice = answer_of(design, question, here, at, row, order, used)
            if line:
                lines.append((0, 0, line))
            if choice is not None:
                chosen[at] = choice
        sheet = Sheet.create({
            "order_id": order, "template_id": template.id, "name": template.name,
            "answer_ids": lines,
        })  # fmt: skip
        for answer in sheet.answer_ids.filtered(lambda a, c=chosen: a.sequence in c):
            choice = answer.choice_ids.sorted("sequence")[chosen[answer.sequence]]
            answer.write({"choice_id": choice.id})
        made[row["id"]] = sheet.id
        env["ir.attachment"].browse(used).unlink()
        env.flush_all()
        env.invalidate_all()
    if not made:
        return
    kept.stamp(Sheet.browse(list(made.values())), [row for row, _order in todo])
    of = {row["id"]: order for row, order in todo}
    kept.chatter(design.model, "fsm.order", of)
    kept.moved(design.model, "pan.fsm.worksheet", made)
    kept.carried(design.table, list(made))
    for field in ASKED.get(design.model, []):  # the files in the lines of a list
        if field["ttype"] == "one2many":
            parent = {
                line["id"]: of[row] for row, lines in design.lines[field["name"]].items()
                if row in of for line in lines
            }  # fmt: skip
            for (line, _name), file in files_of(field["relation"]).items():
                if line in parent:
                    give(file, parent[line])
    env.invalidate_all()
    count["done"] += len(made)


def add_empty(templates, orders):
    """What is still to be filled in."""
    there = {(s.order_id.id, s.template_id.id) for s in env["pan.fsm.worksheet"].search([])}
    for row in kept.rows("project_task"):
        template = templates.get(row.get("worksheet_template_id"))
        order = env["fsm.order"].browse(orders.get(row["id"], []))
        if not template or not order or (order.id, template.id) in there:
            continue
        if order.is_closed or order.signed_on or not template.question_ids:
            count["never"] += 1
            continue
        env["pan.fsm.worksheet"].create({"order_id": order.id, "template_id": template.id})
        count["empty"] += 1


def add_types(templates):
    """What a new job of a project got, is what a work order of a type gets."""
    for row in kept.rows("project_project"):
        template = templates.get(row.get("worksheet_template_id"))
        project = env["project.project"].browse(kept.alive("project.project", [row["id"]]))
        if template and project and row.get("allow_worksheets") is not False:
            kind = env["fsm.order.type"].search([("name", "=", project.name)], limit=1)
            kind = kind or env["fsm.order.type"].create({"name": project.name})
            kind.write({"pan_worksheet_template_ids": [(4, template.id)]})
            count["type"] += 1


def main():
    designs = {r["id"]: r["model"] for r in fetch("designs")}
    links = {model: [f for f in fields if is_link(f)] for model, fields in ASKED.items()}
    rows, other = [], Counter()
    for row in kept.todo("worksheet_template"):
        of = {f["relation"] for f in links.get(designs.get(row["id"]), [])}
        if TASK in of:
            rows.append(row)
        elif not ("quality.check" in of and "pan.quality.template" in env):
            sheets = len(kept.rows((designs.get(row["id"]) or "").replace(".", "_")))
            what = next((QUALITY[m] for m in QUALITY if m in of), "something else than a job")
            other[what, "designs"] += 1
            other[what, "sheets"] += sheets
    for what in sorted({what for what, _n in other}):
        kept.note(
            f"Worksheets of {what} have no place here: {other[what, 'designs']} templates and "
            f"{other[what, 'sheets']} filled in worksheets, with their files, are in the export "
            "only."
        )
    cr.execute("SELECT pan_source_id, id FROM fsm_order WHERE pan_source_model = 'project.task'")
    orders = dict(cr.fetchall())
    if rows:
        templates, asked = load_templates(rows, designs)
        # A template of one company that a job of another has is of every company.
        owner = {o.id: o.company_id.id for o in env["fsm.order"].browse(orders.values())}
        tz = env.company.resource_calendar_id.tz or "UTC"
        for old, template in templates.items():
            design = Design(designs[old], tz)
            link = next(f["name"] for f in links[design.model] if f["relation"] == TASK)
            used = {owner.get(orders.get(r.get(link))) for r in design.rows}
            used |= {
                owner.get(orders.get(r["id"])) for r in kept.rows("project_task")
                if r.get("worksheet_template_id") == old
            }  # fmt: skip
            if template.company_id and used - {None, template.company_id.id}:
                template.company_id = False
                count["company"] += 1
            load_sheets(design, link, template, asked[old], orders)
        add_empty(templates, orders)
        add_types(templates)
        kept.unplaced("worksheet_template", KNOWN.split(), "Worksheets: a template")
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(f"Worksheets: {text.format(count[key])}")


main()
