# Runs in `odoo shell` on the target version, after the load scripts (kept.py in front).
# 1. The customer's own views (Studio's, or made by hand): one that no longer fits loses the
#    parts that point to what is gone, not everything; the whole old text goes in the export.
# 2. What only Enterprise had is written to one zip, /var/lib/odoo/oom_left_behind.zip: a CSV
#    per table with the names of what a row points to, the files, the views. Rows an open app
#    has now are in it too and say so: a column of theirs may have had no place there.
# 3. Chatter and files of records that did not come along are deleted, and so is the schema.
#    A file that Documents shows stays: it is the file's own content from the start of this.
import csv
import io
import json
import re
import zipfile

from lxml import etree

env, cr = kept.env, kept.cr
OUT = "/var/lib/odoo/oom_left_behind.zip"
report = {"views": [], "tables": [], "files": 0, "selections": [], "notes": []}
kept.adopt_files()

# -- 1. views ------------------------------------------------------------------------------


def fits(view, arch=None):
    try:
        with cr.savepoint():
            if arch is not None:
                view.with_context(lang=None).arch_db = arch
            view._check_xml()
            env.flush_all()
        return True
    except Exception:
        env.invalidate_all()
        return False


def prune(node, model):
    """Take out the fields `model` does not have; positions (`position=`) stay what they are."""
    for child in list(node):
        if not isinstance(child.tag, str):
            continue
        inner = model
        if child.tag == "field" and not child.get("position"):
            field = env[model]._fields.get(child.get("name")) if model in env else None
            if field is None:
                node.remove(child)
                continue
            inner = field.comodel_name if field.relational else model
        elif (
            child.tag == "label" and child.get("for") and child.get("for") not in env[model]._fields
        ):
            node.remove(child)
            continue
        prune(child, inner)


def repaired(view):
    """The view's text without what no longer fits, or None when nothing of it does."""
    root = etree.fromstring(view.with_context(lang=None).arch_db)
    if view.model in env:
        prune(root, view.model)
    text = etree.tostring(root, encoding="unicode")
    if fits(view, text):
        return text
    if not view.inherit_id or root.tag != "data":
        return None
    parts, good = (
        [etree.tostring(p, encoding="unicode") for p in root if isinstance(p.tag, str)],
        [],
    )
    for part in parts[:200]:
        if fits(view, f"<data>{''.join([*good, part])}</data>"):
            good.append(part)
    return f"<data>{''.join(good)}</data>" if good else None


cr.execute(
    "SELECT v.id FROM ir_ui_view v WHERE v.active AND NOT EXISTS "
    "(SELECT 1 FROM ir_model_data d JOIN ir_module_module m ON m.name = d.module "
    " WHERE d.model = 'ir.ui.view' AND d.res_id = v.id AND m.state = 'installed') "
    "ORDER BY v.inherit_id NULLS FIRST, v.priority, v.id"
)
for view in env["ir.ui.view"].browse([i for (i,) in cr.fetchall()]):
    if fits(view):
        continue
    old = view.with_context(lang=None).arch_db
    cr.execute(
        "INSERT INTO oom_enterprise.views VALUES (%s, %s, %s, %s, 'no longer fits') "
        "ON CONFLICT DO NOTHING",
        (view.id, view.name, view.model or "", old),
    )
    text = repaired(view)
    with cr.savepoint():
        if (
            text
            and text != "<data/>"
            and "<" in text.removeprefix("<data>").removesuffix("</data>")
        ):
            view.with_context(lang=None).arch_db = text
            what = "adjusted"
        else:
            cr.execute("UPDATE ir_ui_view SET active = false WHERE id = %s", (view.id,))
            env.invalidate_all()
            what = "switched off"
    report["views"].append({"id": view.id, "model": view.model or "", "what": what})
env.flush_all()

# -- 2. what did not come along ------------------------------------------------------------

cr.execute("SELECT model, name, ttype, relation, label FROM oom_enterprise.fields")
fields_of, labels = {}, {}
for model, name, ttype, relation, label in cr.fetchall():
    fields_of.setdefault(model, {})[name] = (ttype, relation)
    labels[(model, name)] = label
cr.execute("SELECT name, model, kind, module FROM oom_enterprise.tables ORDER BY name")
tables = cr.fetchall()
table_of = {model: name for name, model, kind, module in tables if kind == "table"}
cr.execute("SELECT name, id FROM oom_enterprise.carried")
carried = {}
for name, rid in cr.fetchall():
    carried.setdefault(name, set()).add(rid)


def names(relation, ids):
    """{id: a name to read} for the records a column points to, old ones or living ones."""
    out = {}
    if relation in table_of and "name" in kept.columns(table_of[relation]):
        out = {
            r["id"]: kept.text(r["name"]) for r in kept.rows(table_of[relation]) if r["id"] in ids
        }
    if not out and relation in env and not env[relation]._abstract:
        alive = env[relation].sudo().with_context(active_test=False).browse(ids).exists()
        for record in alive:
            try:
                out[record.id] = record.display_name
            except Exception:
                env.invalidate_all()
    return out


def per_company(value):
    """A company-dependent column holds {company id: value}; a translated one {language: text}."""
    return isinstance(value, dict) and bool(value) and all(k.isdigit() for k in value)


def ids_in(value):
    return [i for i in value.values() if i] if per_company(value) else [value] if value else []


def named(value, found):
    if per_company(value):
        return "; ".join(f"{c}: {found.get(i, '')}" for c, i in value.items() if i)
    return found.get(value, "")


def plain(value):
    if per_company(value):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, dict):
        return kept.text(value)
    if isinstance(value, (bytes, memoryview)):
        return ""
    return "" if value is None else value


with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
    for name, model, kind, module in tables:
        cols = kept.columns(name)
        rows = kept.rows(name, order="id" if "id" in cols else "")
        total, done = len(rows), carried.get(name, set())
        if kind != "pairs" and total:
            report["tables"].append(
                {
                    "table": name,
                    "module": module or "",
                    "kind": kind,
                    "rows": total,
                    "carried": sum(r.get("id") in done for r in rows),
                }
            )
        if not rows:
            continue
        heads = list(rows[0])
        if done:
            heads.insert(0, "in the new Odoo")
            rows = [r | {"in the new Odoo": "yes" if r.get("id") in done else "no"} for r in rows]
        links = {
            c: names(fields_of[model][c][1], {i for r in rows for i in ids_in(r[c])})
            for c in heads
            if fields_of.get(model, {}).get(c, ("",))[0] == "many2one"
        }
        text = io.StringIO()
        out = csv.writer(text)
        out.writerow([x for c in heads for x in ([c, f"{c} (name)"] if c in links else [c])])
        for r in rows:
            out.writerow(
                [
                    x
                    for c in heads
                    for x in ([plain(r[c]), named(r[c], links[c])] if c in links else [plain(r[c])])
                ]
            )
        zf.writestr(f"data/{name}.csv", "\ufeff" + text.getvalue())
    if labels:
        text = io.StringIO()
        out = csv.writer(text)
        out.writerow(["model", "field", "label"])
        out.writerows([m, f, label or ""] for (m, f), label in sorted(labels.items()))
        zf.writestr("fields.csv", "\ufeff" + text.getvalue())
    cr.execute("SELECT id, name, model, arch, why FROM oom_enterprise.views ORDER BY id")
    for vid, name, model, arch, why in cr.fetchall():
        clean = re.sub(r"[^\w.-]+", "_", f"{model}-{name}")[:80]
        zf.writestr(f"views/{vid}-{clean}.xml", f"<!-- {why} -->\n{arch or ''}")
    parked = (
        env["ir.attachment"]
        .sudo()
        .with_context(active_test=False)
        .search(
            [
                ("res_model", "=like", "oom:%"),
                ("res_field", "in", [False, *["datas", "image_1920"]]),
            ]
        )
    )
    for file in parked:
        if file.type == "binary" and file.store_fname and not file.res_field:
            clean = re.sub(r"[^\w. -]+", "_", file.name or "file")[-100:]
            zf.writestr(
                f"files/{file.res_model[4:]}/{file.res_id}/{file.id}-{clean}", file.raw or b""
            )
            report["files"] += 1
    cr.execute(
        "SELECT model, res_id, date, subject, body, message_type FROM mail_message "
        "WHERE model LIKE 'oom:%' AND coalesce(body, '') NOT IN ('', '<p></p>') ORDER BY id"
    )
    messages = cr.fetchall()
    if messages:
        text = io.StringIO()
        out = csv.writer(text)
        out.writerow(["model", "record", "date", "subject", "body", "type"])
        out.writerows([m[0][4:], *map(plain, m[1:])] for m in messages)
        zf.writestr("data/messages.csv", "\ufeff" + text.getvalue())
    report["messages"] = len(messages)

cr.execute("SELECT model, field, value, count(*) FROM oom_enterprise.selections GROUP BY 1, 2, 3")
report["selections"] = [
    {"model": m, "field": f, "value": v, "rows": n} for m, f, v, n in cr.fetchall()
]
cr.execute("SELECT id, model FROM oom_enterprise.views WHERE why = 'on Enterprise' ORDER BY id")
report["views"] += [
    {"id": i, "model": m or "", "what": "went with Enterprise"} for i, m in cr.fetchall()
]
cr.execute("SELECT what, n FROM oom_enterprise.notes WHERE what NOT LIKE 'selection:%' AND n > 0")
report["notes"] = [{"what": w, "n": n} for w, n in cr.fetchall()]
cr.execute("SELECT model, name FROM oom_enterprise.fields WHERE state = 'manual' ORDER BY 1, 2")
report["custom_fields"] = [dict(zip(("model", "field"), r, strict=True)) for r in cr.fetchall()]

# -- 3. clean up ---------------------------------------------------------------------------

if parked:
    parked.unlink()
env["ir.attachment"].sudo().search(
    [("res_model", "=like", "oom:%"), ("res_field", "!=", False)]
).unlink()
cr.execute("DELETE FROM mail_followers WHERE res_model LIKE 'oom:%'")
cr.execute("DELETE FROM mail_message WHERE model LIKE 'oom:%'")
if "rating.rating" in env:
    cr.execute("DELETE FROM rating_rating WHERE res_model LIKE 'oom:%'")
cr.execute("DROP SCHEMA oom_enterprise CASCADE")
cr.commit()
print("OOM settle " + json.dumps(report))
