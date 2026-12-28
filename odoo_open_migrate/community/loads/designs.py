"""The worksheets somebody drew in Studio, for the load scripts that `plan.DESIGNS` names.

What a design asks (`asked`), how its form shows it (`shown`) and what was filled in, read from
the backup. The script has `count`, a Counter: `looked` is what a question showed of another record.
"""

import pytz
from lxml import etree
from odoo.tools import html2plaintext
from odoo.tools.template_inheritance import apply_inheritance_specs

cr = env.cr
KINDS = {
    "char": "text", "text": "long_text", "html": "long_text", "boolean": "check",
    "integer": "number", "float": "number", "monetary": "number", "date": "date",
    "datetime": "text", "selection": "choice", "many2one": "text", "reference": "text",
    "many2many": "long_text", "one2many": "long_text",
}  # fmt: skip
OWNERS = ("project.task", "quality.check", "maintenance.request")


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
    return field["ttype"] == "many2one" and field["relation"] in OWNERS


def label_of(question):
    return kept.text(question["label"]) or question["name"]


def options_of(question):
    """{value: its name}, every name once."""
    out = {}
    for value, name in question["options"] or []:
        name = kept.text(name) or value
        out[value] = f"{name} ({value})" if name in out.values() else name
    return out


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


def quality_questions(model):
    """What a design asks of a quality check, as its app asks it: `answer` is the kind."""
    answers = {"number": "measure", "check": "pass_fail"}
    return [
        q | {"answer": answers.get(q["kind"], "text")}
        for q in questions_of(model)
        if not isinstance(q, str) and q["shown"] and q["ttype"] != "binary"
    ]
