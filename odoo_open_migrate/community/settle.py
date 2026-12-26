# Runs in `odoo shell` on the target version, after the load scripts (kept.py in front).
# 1. Views. One of a module that somebody changed by hand and the update put back gets the
#    change again when the backup was on this version already. One of the customer's own
#    (Studio's, or made by hand) that no longer fits loses the parts that point to what is gone,
#    not everything. The whole old text of each that is not as it was goes in the export.
# 2. What only Enterprise had is written to one zip, /var/lib/odoo/oom_left_behind.zip: a CSV
#    per table with the names of what a row points to, the files, the views. Rows an open app
#    has now are in it too and say so: a column of theirs may have had no place there.
# 3. Chatter and files of records that did not come along are deleted, and so is the schema.
#    Only what was written to the zip is deleted; anything else stops the step.
#    A file that Documents shows stays: it is the file's own content from the start of this.
import binascii
import csv
import io
import json
import re
import shutil
import tempfile
import zipfile

from lxml import etree
from psycopg2.extras import Json

env, cr = kept.env, kept.cr
OUT = "/var/lib/odoo/oom_left_behind.zip"
CHUNK = 8 << 20  # of a file that is read out of the database
BATCH = 1000
report = {"views": [], "tables": [], "files": 0, "links": 0, "files_missing": 0, "selections": []}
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


def adjusted(view):
    """Take out what no longer fits; False when nothing of the view does. `fits` writes what
    it finds good, so the text that is left is the view's own by then."""
    root = etree.fromstring(view.with_context(lang=None).arch_db)
    if view.model in env:
        prune(root, view.model)
    if fits(view, etree.tostring(root, encoding="unicode")):
        return root.tag != "data" or any(isinstance(p.tag, str) for p in root)
    if not view.inherit_id or root.tag != "data":
        return False
    good = []
    for part in [etree.tostring(p, encoding="unicode") for p in root if isinstance(p.tag, str)]:
        if fits(view, f"<data>{''.join([*good, part])}</data>"):
            good.append(part)
    return bool(good)


def set_aside(vid, name, model, arch, what):
    """Into the export with its whole old text, and into the report."""
    cr.execute(
        "INSERT INTO oom_enterprise.views VALUES (%s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
        (vid, name, model or "", json.dumps(arch), what),
    )
    cr.execute(
        "SELECT min(module) FROM ir_model_data WHERE model = 'ir.ui.view' AND res_id = %s", (vid,)
    )
    app = cr.fetchone()[0] or ""
    report["views"].append(
        {"id": vid, "model": model or "", "what": what, "app": app, "name": name}
    )


def switch(ids, on):
    cr.execute("UPDATE ir_ui_view SET active = %s WHERE id = ANY(%s)", (on, list(ids)))
    env.invalidate_all()


def write(view_id, arch):
    """The text in every language, as it was in the database."""
    sql = "UPDATE ir_ui_view SET arch_db = %s, arch_updated = true WHERE id = %s"
    cr.execute(sql, (Json(arch), view_id))
    env.invalidate_all()


# A view is checked together with every active one on the same screen, so one that does not fit
# would make all of them look wrong. The customer's own are off first and come back one by one.
cr.execute(
    "WITH RECURSIVE t AS (SELECT id, 0 AS depth FROM ir_ui_view WHERE inherit_id IS NULL "
    "  UNION ALL SELECT v.id, t.depth + 1 FROM ir_ui_view v JOIN t ON v.inherit_id = t.id "
    "  WHERE t.depth < 50) "
    "SELECT v.id FROM ir_ui_view v JOIN t ON t.id = v.id WHERE v.active AND NOT EXISTS "
    "(SELECT 1 FROM ir_model_data d JOIN ir_module_module m ON m.name = d.module "
    " WHERE d.model = 'ir.ui.view' AND d.res_id = v.id AND m.state = 'installed') "
    "ORDER BY t.depth, v.priority, v.id"
)
theirs = [i for (i,) in cr.fetchall()]
switch(theirs, False)

View = env["ir.ui.view"].with_context(active_test=False)
cr.execute("SELECT latest_version FROM ir_module_module WHERE name = 'base'")
series = cr.fetchone()[0].split(".")[:2]
cr.execute(
    "SELECT e.id, e.name, e.model, e.arch, e.base, v.arch_db FROM oom_enterprise.edited e "
    "LEFT JOIN ir_ui_view v ON v.id = e.id ORDER BY v.inherit_id NULLS FIRST, e.id"
)
for vid, name, model, old, base, now in cr.fetchall():
    if now and now.get("en_US") == old.get("en_US"):
        continue
    view, what = View.browse(vid), "put back to the standard view"
    if not now:
        what = "not in the new Odoo"
    elif base.split(".")[:2] == series:  # else the edit is on another version's view
        write(vid, old)
        if fits(view):
            continue
        if adjusted(view):
            what = "adjusted"
        else:
            write(vid, now)
    set_aside(vid, name, model, old, what)

for view in env["ir.ui.view"].browse(theirs):
    switch(view.ids, True)
    if fits(view):
        continue
    cr.execute("SELECT arch_db FROM ir_ui_view WHERE id = %s", (view.id,))
    old, what = cr.fetchone()[0], "adjusted"
    if not adjusted(view):
        write(view.id, old)
        switch(view.ids, False)
        what = "switched off"
    set_aside(view.id, view.name, view.model, old, what)
env.flush_all()

# The colour of a person or machine was Planning's in 18.0 and is Odoo's own in 19.0, which gave
# every one the same.
if "color" in kept.columns("resource_resource") and "color" in env["resource.resource"]._fields:
    cr.execute(
        f"UPDATE resource_resource r SET color = k.color FROM {kept._from('resource_resource')} k "
        "WHERE k.id = r.id AND k.color IS NOT NULL"
    )
    env.invalidate_all()

# -- 2. what did not come along ------------------------------------------------------------

cr.execute("SELECT model, name, ttype, relation, label FROM oom_enterprise.fields")
fields_of, labels = {}, {}
for model, name, ttype, relation, label in cr.fetchall():
    fields_of.setdefault(model, {})[name] = (ttype, relation)
    labels[(model, name)] = label
cr.execute("SELECT name, model, kind, module FROM oom_enterprise.tables ORDER BY name")
tables = cr.fetchall()
table_of = {model: name for name, model, kind, module in tables if kind == "table"}


def names(relation, ids):
    """{id: a name to read} for the records a column points to, old ones or living ones."""
    out, ids = {}, [i for i in ids if i]
    if relation in table_of and "name" in kept.columns(table_of[relation]):
        cr.execute(
            f"SELECT id, name FROM {kept._from(table_of[relation])} WHERE id = ANY(%s)", (ids,)
        )
        out = {i: kept.text(name) for i, name in cr.fetchall()}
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
    return "" if value is None else value


def safe(text, last=80):
    """One part of a path in the zip."""
    return re.sub(r"[^\w. -]+", "_", str(text or ""))[-last:].strip(". ") or "_"


def table(zf, path, heads, rows):
    """A CSV that Excel opens as UTF-8, written row by row."""
    with (
        zf.open(path, "w", force_zip64=True) as raw,
        io.TextIOWrapper(raw, "utf-8-sig", newline="") as text,
    ):
        out = csv.writer(text)
        out.writerow(heads)
        out.writerows(rows)


def pieces(source, column, rid):
    """A binary column of one row, a chunk at a time."""
    at = 1
    while True:
        cr.execute(f'SELECT substring("{column}" FROM %s FOR %s) FROM {source} WHERE id = %s',
                   (at, CHUNK, rid))  # fmt: skip
        part = bytes(cr.fetchone()[0])
        if not part:
            return
        yield part
        at += len(part)


def put(zf, path, parts):
    with zf.open(path, "w", force_zip64=True) as out:
        for part in parts:
            out.write(part)


def put_column(zf, path, source, column, rid):
    """A binary field kept in its own table: Odoo stores it there as base64. Written as the
    file it is, or as it stands when it is not base64."""
    with tempfile.TemporaryFile() as plain_file:
        rest = b""
        try:
            for part in pieces(source, column, rid):
                rest += part.translate(None, b"\r\n ")
                whole = len(rest) // 4 * 4
                plain_file.write(binascii.a2b_base64(rest[:whole], strict_mode=True))
                rest = rest[whole:]
            decoded = not rest
        except binascii.Error:
            decoded = False
        if not decoded:
            return put(zf, path, pieces(source, column, rid))
        plain_file.seek(0)
        with zf.open(path, "w", force_zip64=True) as out:
            shutil.copyfileobj(plain_file, out, CHUNK)


def export_table(zf, name, model, kind, module):
    source = kept._from(name)
    cr.execute(
        "SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = %s "
        "AND table_name = %s ORDER BY ordinal_position",
        (kept.SCHEMA, kept._tables[name][0]),
    )
    cols = dict(cr.fetchall())
    blobs = [c for c, what in cols.items() if what == "bytea"]
    picked = ", ".join(f'"{c}" IS NOT NULL AS "{c}"' if c in blobs else f'"{c}"' for c in cols)
    cr.execute(f"SELECT {picked} FROM {source}" + (" ORDER BY id" if "id" in cols else ""))
    rows = [dict(zip(cols, row, strict=True)) for row in cr.fetchall()]
    done = carried.get(name, set())
    if kind != "pairs" and rows:
        report["tables"].append(
            {
                "table": name,
                "module": module or "",
                "kind": kind,
                "rows": len(rows),
                "carried": sum(r.get("id") in done for r in rows),
            }
        )
    if not rows:
        return
    if blobs and "id" not in cols:
        raise RuntimeError(f"settle: {name} has files but no id, they cannot be exported")
    for c in blobs:
        for r in rows:
            r[c] = f"files/{safe(model or name)}/{r['id']}/{safe(c)}/content" if r[c] else ""
    links = {
        c: names(fields_of[model][c][1], {i for r in rows for i in ids_in(r[c])})
        for c in cols
        if fields_of.get(model, {}).get(c, ("",))[0] == "many2one"
    }
    heads = [x for c in cols for x in ([c, f"{c} (name)"] if c in links else [c])]

    def line(r):
        out = [("yes" if r.get("id") in done else "no")] if done else []
        for c in cols:
            out += [plain(r[c]), named(r[c], links[c])] if c in links else [plain(r[c])]
        return out

    heads = ["in the new Odoo", *heads] if done else heads
    table(zf, f"data/{name}.csv", heads, map(line, rows))
    for c in blobs:
        for r in rows:
            if r[c]:
                put_column(zf, r[c], source, c, r["id"])
                report["files"] += 1


def export_files(zf):
    """Every attachment of what did not come along, wherever its content is, and the files of
    Enterprise's fields on Community's records. Returns the ids that may be deleted."""
    cr.execute(
        "SELECT a.id, a.name, a.url, a.store_fname, a.db_datas IS NOT NULL, a.res_model, "
        "a.res_field, a.res_id FROM ir_attachment a WHERE a.res_model LIKE 'oom:%' OR EXISTS "
        "(SELECT 1 FROM oom_enterprise.fields f WHERE f.model = a.res_model "
        " AND f.name = a.res_field) AND NOT EXISTS (SELECT 1 FROM ir_model_fields i "
        " WHERE i.model = a.res_model AND i.name = a.res_field) ORDER BY a.id"
    )
    index, parked = [], []
    for aid, name, url, stored, in_db, model, field, rid in cr.fetchall():
        if model.startswith("oom:"):
            parked.append(aid)
            model = model[4:]
        inside = [safe(field)] if field else []
        path = "/".join(["files", safe(model), str(rid or 0), *inside, f"{aid}-{safe(name)}"])
        if stored:
            try:
                source = open(env["ir.attachment"]._full_path(stored), "rb")  # noqa: SIM115
            except FileNotFoundError:  # not in the backup either
                report["files_missing"] += 1
                path, what = "", "not in the backup"
            else:
                with source, zf.open(path, "w", force_zip64=True) as out:
                    shutil.copyfileobj(source, out, CHUNK)
                what = "file"
        elif in_db:
            put(zf, path, pieces("ir_attachment", "db_datas", aid))
            what = "file"
        elif url:
            path, what = "", "link"
        else:
            put(zf, path, [])
            what = "empty file"
        report["files"] += bool(path)
        report["links"] += what == "link"
        index.append([model, rid or "", field or "", name or "", what, path, url or ""])
    if index:
        heads = ["model", "record", "field", "name", "what", "path", "url"]
        table(zf, "files.csv", heads, index)
    return parked


def batches(sql):
    """The rows of `sql`, BATCH at a time: it asks for the id to go on after, which is its first
    column, and for how many."""
    last = 0
    while True:
        cr.execute(sql, (last, BATCH))
        rows = cr.fetchall()
        if not rows:
            return
        yield from rows
        last = rows[-1][0]


def export_messages(zf):
    """All of the chatter: a message without a text is a change of a field, whose old and new
    value are in data/mail_tracking_value.csv."""
    cr.execute("SELECT count(*) FROM mail_message WHERE model LIKE 'oom:%'")
    report["messages"] = cr.fetchone()[0]
    if report["messages"]:
        heads = ["id", "model", "record", "date", "author", "subject", "body"]
        heads += ["type", "subtype", "internal"]
        rows = batches(
            "SELECT m.id, substr(m.model, 5), m.res_id, m.date, coalesce(p.name, m.email_from), "
            "m.subject, m.body, m.message_type, s.name, m.is_internal FROM mail_message m "
            "LEFT JOIN res_partner p ON p.id = m.author_id "
            "LEFT JOIN mail_message_subtype s ON s.id = m.subtype_id "
            "WHERE m.model LIKE 'oom:%%' AND m.id > %s ORDER BY m.id LIMIT %s"
        )
        table(zf, "data/messages.csv", heads, (map(plain, row) for row in rows))


def export_ratings(zf):
    report["ratings"] = 0
    if "rating.rating" not in env:
        return
    cr.execute("SELECT * FROM rating_rating WHERE res_model LIKE 'oom:%' ORDER BY id")
    heads, rows = [c.name for c in cr.description], cr.fetchall()
    report["ratings"] = len(rows)
    if rows:
        at = heads.index("res_model")
        rows = [[*row[:at], row[at][4:], *row[at + 1 :]] for row in rows]
        table(zf, "data/ratings.csv", heads, (map(plain, row) for row in rows))


def texts(arch):
    """{language: text} of a view as it was set aside: its column, or that as text."""
    found = json.loads(arch or "{}")
    return {lang: text for lang, text in found.items() if not lang.startswith("_")}


report["expected"] = kept.expected()
report["became"] = kept.became()


# A field change whose message has a record here came along with it.
if kept.has("mail_tracking_value"):
    cr.execute(
        "INSERT INTO oom_enterprise.carried SELECT 'mail_tracking_value', t.id "
        "FROM mail_tracking_value t JOIN mail_message m ON m.id = t.mail_message_id "
        f"JOIN {kept._from('mail_tracking_value')} k ON k.id = t.id "
        "WHERE coalesce(m.model, '') NOT LIKE 'oom:%' ON CONFLICT DO NOTHING"
    )
cr.execute("SELECT name, id FROM oom_enterprise.carried")
carried = {}
for name, rid in cr.fetchall():
    carried.setdefault(name, set()).add(rid)

with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
    for name, model, kind, module in tables:
        export_table(zf, name, model, kind, module)
    if labels:
        rows = [[m, f, label or ""] for (m, f), label in sorted(labels.items())]
        table(zf, "fields.csv", ["model", "field", "label"], rows)
    cr.execute("SELECT id, name, model, arch, why FROM oom_enterprise.views ORDER BY id")
    for vid, name, model, arch, why in cr.fetchall():
        said = texts(arch)
        first = said.get("en_US") or next(iter(said.values()), "")
        for lang, text in said.items():
            if text != first:
                zf.writestr(f"views/{vid}-{safe(f'{model}-{name}')}.{safe(lang)}.xml", text)
        zf.writestr(f"views/{vid}-{safe(f'{model}-{name}')}.xml", f"<!-- {why} -->\n{first}")
    parked = export_files(zf)
    export_messages(zf)
    export_ratings(zf)

cr.execute("SELECT model, field, value, count(*) FROM oom_enterprise.selections GROUP BY 1, 2, 3")
report["selections"] = [
    {"model": m, "field": f, "value": v, "rows": n} for m, f, v, n in cr.fetchall()
]
cr.execute(
    "SELECT id, model, name FROM oom_enterprise.views WHERE why = 'on Enterprise' ORDER BY id"
)
report["views"] += [
    {"id": i, "model": m or "", "what": "went with Enterprise", "app": "", "name": n}
    for i, m, n in cr.fetchall()
]
cr.execute("SELECT what, n FROM oom_enterprise.notes WHERE what NOT LIKE 'selection:%' AND n > 0")
report["notes"] = [{"what": w, "n": n} for w, n in cr.fetchall()]
cr.execute("SELECT model, name FROM oom_enterprise.fields WHERE state = 'manual' ORDER BY 1, 2")
report["custom_fields"] = [dict(zip(("model", "field"), r, strict=True)) for r in cr.fetchall()]

# -- 3. clean up ---------------------------------------------------------------------------

for i in range(0, len(parked), BATCH):
    env["ir.attachment"].sudo().browse(parked[i : i + BATCH]).unlink()
cr.execute("SELECT count(*) FROM ir_attachment WHERE res_model LIKE 'oom:%'")
if n := cr.fetchone()[0]:
    raise RuntimeError(f"settle: {n} files are neither in the export nor in the new Odoo")
cr.execute("DELETE FROM mail_followers WHERE res_model LIKE 'oom:%'")
if cr.rowcount:
    report["notes"].append({"what": "followers", "n": cr.rowcount})
cr.execute("DELETE FROM mail_message WHERE model LIKE 'oom:%'")
if "rating.rating" in env:
    cr.execute("DELETE FROM rating_rating WHERE res_model LIKE 'oom:%'")
kept.stop_timers()
cr.execute("DROP SCHEMA oom_enterprise CASCADE")
cr.commit()
print("OOM settle " + json.dumps(report))
