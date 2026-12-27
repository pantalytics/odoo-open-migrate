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
worksheets of quality checks and maintenance requests have no place here: left_behind.zip.
"""

import base64
import io
from collections import Counter

import pytz
from lxml import etree
from odoo.addons.pan_field_service.models.images import printable
from odoo.addons.pan_field_service_worksheet.models.importing import IMPORT
from odoo.tools import html2plaintext
from odoo.tools.template_inheritance import apply_inheritance_specs
from PIL import Image

TASK = "project.task"
KINDS = {
    "char": "text", "text": "long_text", "html": "long_text", "boolean": "check",
    "integer": "number", "float": "number", "monetary": "number", "date": "date",
    "datetime": "text", "selection": "choice", "many2one": "text", "reference": "text",
    "many2many": "long_text", "one2many": "long_text",
}  # fmt: skip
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


def fetch(table, order="id"):
    cr.execute(f"SELECT * FROM {kept.SCHEMA}.{table} ORDER BY {order}")
    return cr.dictfetchall()


def grouped(rows, key):
    out = {}
    for row in rows:
        out.setdefault(row[key], []).append(row)
    return out


ASKED = grouped(fetch("asked"), "model")
SHOWN = grouped(fetch("shown", "priority, id"), "model")


# -- what a design asks --------------------------------------------------------------------------


def form_of(model):
    """The form with what Studio put in it, as one."""
    views = SHOWN.get(model, [])
    base = next((v for v in views if not v["inherit_id"]), None)
    if not base:
        return None
    arch, todo = etree.fromstring(kept.text(base["arch"])), [base["id"]]
    while todo:
        over = todo.pop(0)
        for view in views:
            if view["inherit_id"] == over:
                try:
                    arch = apply_inheritance_specs(arch, etree.fromstring(kept.text(view["arch"])))
                except ValueError:
                    continue  # it changed what is not there any more: Odoo did not show it either
                todo.append(view["id"])
    return arch


def in_order(arch):
    """The headings and fields of a form as a person reads them. A list inside a field is not
    looked into: its columns are no questions."""
    if not isinstance(arch.tag, str) or arch.get("invisible") in ("1", "True", "true"):
        return
    if arch.tag == "field":
        yield arch
    elif arch.tag in ("page", "group", "separator") and (arch.get("string") or "").strip():
        yield arch.get("string").strip()
    for child in arch if arch.tag != "field" else ():
        yield from in_order(child)


def kind_of(field, widget):
    if field["ttype"] == "binary":
        return {"signature": "signature", "image": "photo"}.get(widget, "file")
    if field["ttype"] == "selection" and not field["options"]:
        return "text"
    return KINDS.get(field["ttype"], "long_text")


def questions_of(model):
    """What is asked, in order: headings as text, the rest as a dict. What the form does not show
    comes last: it is only on a worksheet where it is filled in."""
    fields = {f["name"]: f for f in ASKED.get(model, []) if not is_link(f)}
    arch, out, names_of_files = form_of(model), [], {"x_name"}
    for item in in_order(arch) if arch is not None else ():
        if isinstance(item, str):
            out.append(item)
            continue
        field = fields.pop(item.get("name"), None)
        names_of_files.add(item.get("filename"))
        if field and not field["stored"] and field["ttype"] != "one2many":
            count["looked"] += 1
        elif field:
            label = item.get("string") or field["label"]
            required = field["required"] or item.get("required") in ("1", "True", "true")
            out.append(field | {
                "kind": kind_of(field, item.get("widget")), "label": label, "shown": True,
                "required": required, "filename": item.get("filename"),
            })  # fmt: skip
    for field in fields.values():
        if field["stored"] or field["ttype"] == "one2many":
            out.append(field | {
                "kind": kind_of(field, None), "shown": arch is None, "filename": None,
            })  # fmt: skip
    out = [q for q in out if isinstance(q, str) or q["name"] not in names_of_files]
    # a heading with nothing under it
    return [
        q for q, after in zip(out, [*out[1:], ""], strict=True)
        if not isinstance(q, str) or not isinstance(after, str)
    ]  # fmt: skip


def is_link(field):  # to what the worksheet is of
    return field["ttype"] == "many2one" and field["relation"] in (TASK, *QUALITY)


def label_of(question):
    return kept.text(question["label"]) or question["name"]


def options_of(question):
    """{value: its name}, every name once."""
    out = {}
    for value, name in question["options"] or []:
        name = kept.text(name) or value
        out[value] = f"{name} ({value})" if name in out.values() else name
    return out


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


class Design:
    """The filled in worksheets of one design, with all that hangs on them read at once."""

    def __init__(self, model, tz):
        self.model, self.table, self.tz = model, model.replace(".", "_"), tz
        self.rows = kept.todo(self.table)
        self.links, self.lines, self.inner = {}, {}, {}
        for field in ASKED.get(model, []):
            if field["ttype"] == "many2many":
                self.links[field["name"]] = kept.linked(model, field["name"])
            elif field["ttype"] == "one2many":
                rows = kept.rows((field["relation"] or "").replace(".", "_"))
                self.lines[field["name"]] = grouped(
                    [r for r in rows if r.get(field["relation_field"])], field["relation_field"]
                ) if rows and field["relation_field"] in rows[0] else {}  # fmt: skip
        self.files = files_of(model)

    def text(self, field, row):
        """The answer as a person reads it, '' for none."""
        kind, name = field["ttype"], field["name"]
        if kind == "many2many":
            return "\n".join(kept.called(field["relation"], self.links[name].get(row["id"], [])))
        if kind == "one2many":
            return "\n".join(self.list_of(field, row))
        value = row.get(name)
        if value in (None, "", False):
            return ""
        if kind == "html":
            return html2plaintext(value).strip()
        if kind == "datetime":
            moment = pytz.utc.localize(value).astimezone(pytz.timezone(self.tz))
            return f"{moment:%Y-%m-%d %H:%M} ({self.tz})"
        if kind == "many2one":
            return kept.called(field["relation"], [value])[0]
        if kind == "reference" and "," in str(value):
            model, _comma, old = value.partition(",")
            return kept.called(model, [int(old)])[0] if old.isdigit() else value
        return kept.text(value) if isinstance(value, dict) else str(value)

    def list_of(self, field, row):
        lines, relation = self.lines[field["name"]].get(row["id"], []), field["relation"]
        asked = [f for f in ASKED.get(relation, []) if f["name"] != field["relation_field"]]
        if not asked:
            return kept.called(relation, [line["id"] for line in lines])
        if relation not in self.inner:
            self.inner[relation] = Design(relation, self.tz)
        out = []
        for line in lines:
            texts = [
                (label_of(f), self.inner[relation].text(f, line))
                for f in asked
                if f["ttype"] != "binary"
            ]
            out.append(", ".join(f"{label}: {text}" for label, text in texts if text) or "-")
        kept.carried(relation.replace(".", "_"), [line["id"] for line in lines])
        return out


def files_of(model):
    """{(record, field): attachment}: Studio's files are files of a field."""
    found = env["ir.attachment"].search(
        [("res_model", "=", f"oom:{model}"), ("res_field", "!=", False)]
    )
    return {(f.res_id, f.res_field): f for f in found}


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
        else:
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
