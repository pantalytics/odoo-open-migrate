"""Enterprise PLM into Open PLM (`pan_plm`): the engineering changes.

    mrp_eco                                     pan.plm.change
    mrp_eco_approval                            pan.plm.approval: the last answer of each role
    product_document of a change                its design files, each a copy of what it came from
    mrp_eco_bom_change, mrp_eco_routing_change  pan.plm.change.line, as text, of an applied change

An applied change is history: its versions, who approved it and what it changed. Nothing is applied
again. Of an open one the app works out what changed from the two versions, so it has to know which
line of the new one was copied from which of the current one. Enterprise did not keep that: a line
is taken for the copy of the one with the same product, or operation with the same name (`pair`).
"""

CHANGE = "pan.plm.change"
env = env(
    context={
        **env.context,
        "active_test": False,
        "tracking_disable": True,
        "mail_activity_quick_update": True,  # who has to approve heard that already: no mail
    }
)
cr = env.cr
STATES = {
    "confirmed": "draft", "progress": "progress", "rebase": "progress", "conflict": "progress",
    "done": "done",
}  # fmt: skip
APPLY = {"bom": "bom", "product": "product"}
WHEN = {"asap": "asap", "date": "date"}
ACTIONS = {"add": "add", "remove": "remove", "update": "update"}
ANSWERS = {"approved": "approved", "rejected": "rejected"}
KNOWN = """id name active color priority type_id stage_id user_id company_id note type
    product_tmpl_id bom_id new_bom_id current_bom_id production_id state effectivity
    effectivity_date kanban_state email_cc will_update_version displayed_image_id allow_apply_change
    message_main_attachment_id create_uid create_date write_uid write_date"""
direct = Direct(kept, "PLM", """
word|{} engineering changes had a value we do not know. They have the app's own here, the old ones
 are in the export.
type|{} engineering changes had no type. They are in the export only.
product|{} engineering changes had no product any more. They are in the export only.
stage|{} engineering changes had no stage. They are in the first one of their type.
start|{} engineering changes were in progress without a new version. They are To Do here: Start
 makes the version.
since|{} open engineering changes were started before their bill of materials was changed. Here they
 are compared with what it is now: look at What Changed before you approve.
date|{} open engineering changes have an effective date. Apply plans them for that date.
blocked|{} open engineering changes were blocked. That is in their chatter now.
again|{} answers to an approval were followed by another one of the same role. The last one stays,
 the history names them.
left|{} approvals have no role or change any more. They are in the export only.
file|{} design files had no copy on an open engineering change of their product. They are on it now,
 as they are: archive them there when the change was to take them out.
line|{} lines of applied engineering changes are about a part that is not there any more. They have
 no name.
""")  # fmt: skip


def change_values(row, here, first):
    new, bom = here("new_bom_id", row), here("bom_id", row)
    state = direct.word("mrp_eco", row, "state", STATES, "draft")
    on = direct.word("mrp_eco", row, "type", APPLY, "bom" if bom else "product")
    if state == "progress" and on == "bom" and not (new and bom):
        state = "draft"
        direct.add("start")
    direct.add("since", state == "progress" and row.get("state") in ("rebase", "conflict"))
    stage = stages.get(row.get("stage_id"))
    direct.add("stage", not stage)
    if on == "product":
        at = products.get(row["product_tmpl_id"]) or 1
        version = {"draft": None, "progress": at + 1}.get(state)
    else:
        version = versions.get(new) if state != "draft" else None
    dated = row.get("effectivity") == "date"
    direct.add("date", state in ("draft", "progress") and dated)
    return {
        "name": kept.text(row.get("name")) or f"ECO {row['id']}",
        "number": "/",
        "active": row.get("active") is not False,
        "color": row.get("color") or 0,
        "priority": row["priority"] if row.get("priority") in ("0", "1") else "0",
        "type_id": types[row["type_id"]],
        "stage_id": stage or first[types[row["type_id"]]],
        "user_id": direct.user(row.get("user_id")),
        "company_id": row.get("company_id") or first_company,
        "note": kept.text(row.get("note")) or None,
        "email_cc": row.get("email_cc") or None,
        "apply_on": on,
        "product_tmpl_id": row["product_tmpl_id"],
        "bom_id": bom,
        "new_bom_id": new if state != "draft" else None,
        "production_id": here("production_id", row),
        "state": state,
        "effectivity": direct.word("mrp_eco", row, "effectivity", WHEN, "asap"),
        "effectivity_date": row.get("effectivity_date"),
        # Enterprise wrote there when it was applied.
        "done_date": row.get("effectivity_date") if state == "done" else None,
        "version": version,
        **direct.log(row),
    }


def load_changes():
    """{old id: new id}. One without a type or a product cannot be here."""
    rows, templates = kept.rows("mrp_eco"), "product.template"
    alive = {
        "product_tmpl_id": kept.alive(templates, {r.get("product_tmpl_id") for r in rows}),
        "bom_id": kept.alive("mrp.bom", {r.get("bom_id") for r in rows}),
        "new_bom_id": kept.alive("mrp.bom", {r.get("new_bom_id") for r in rows}),
        "production_id": kept.alive("mrp.production", {r.get("production_id") for r in rows}),
    }
    boms = env["mrp.bom"].browse(alive["bom_id"])
    product_of = {bom.id: bom.product_tmpl_id.id for bom in boms}

    def here(name, row):
        return row.get(name) if row.get(name) in alive[name] else None

    mine = []
    for row in rows:
        # Of a change on a bill of materials the product is the one that is made with it.
        product = here("product_tmpl_id", row) or product_of.get(row.get("bom_id"))
        direct.add("type", row.get("type_id") not in types)
        direct.add("product", row.get("type_id") in types and not product)
        if row.get("type_id") in types and product:
            mine.append({**row, "product_tmpl_id": product})
    first = {i: env[CHANGE].new({"type_id": i})._stages()[:1].id for i in types.values()}
    new = direct.insert("pan_plm_change", [change_values(r, here, first) for r in mine])
    ids = dict(zip((r["id"] for r in mine), new, strict=True))
    kept.chatter("mrp.eco", CHANGE, ids)
    pairs = {
        (ids.get(c), tags.get(t))
        for c, found in kept.linked("mrp.eco", "tag_ids").items()
        for t in found
    }
    direct.link(CHANGE, "tag_ids", {p for p in pairs if all(p)})
    cr.execute(
        "UPDATE mrp_bom b SET pan_change_id = c.id FROM pan_plm_change c WHERE c.new_bom_id = b.id"
    )
    env.invalidate_all()
    stuck = [r for r in mine if r.get("kanban_state") == "blocked" and r["state"] != "done"]
    said = [env[CHANGE].browse(ids[r["id"]])._message_log(body="Blocked").id for r in stuck]
    direct.add("blocked", len(said))
    direct.carried("mrp_eco", ids)
    return ids


def load_approvals(ids):
    """One answer per role and change: the last one that was asked. One that was closed without an
    answer says nothing."""
    rows, last = kept.rows("mrp_eco_approval"), {}
    for row in rows:
        key = ids.get(row.get("eco_id")), roles.get(row.get("approval_template_id"))
        if not all(key):
            direct.add("left")
            continue
        answer = ANSWERS.get(row.get("status"))
        if key in last and not answer and row.get("is_closed"):
            continue
        direct.add("again", key in last and bool(last[key]["answer"]))
        last[key] = {
            "change_id": key[0],
            "role_id": key[1],
            "answer": answer,
            "user_id": direct.user(row.get("user_id")) if answer else None,
            "date": row.get("approval_date") if answer else None,
            **direct.log(row),
        }
        placed.append(row["id"])
    asked = env["pan.plm.role"].browse({role for _change, role in last})
    order = {r.id: (r.stage_id.id, r.stage_id.sequence, r.sequence) for r in asked}
    for (_change, role), row in last.items():
        row["stage_id"], row["stage_sequence"], row["role_sequence"] = order[role]
    direct.insert("pan_plm_approval", list(last.values()))
    kept.carried("mrp_eco_approval", placed)


# -- what an applied change changed ----------------------------------------------------------


def amount(quantity, unit):
    return " ".join(filter(None, [f"{float(quantity or 0):g}", names["uom.uom"].get(unit)]))


def names_of(rows, **columns):
    """{model: {id: name}} of what the lines point to."""
    found = {}
    for name, model in columns.items():
        records = env[model].browse(kept.alive(model, {r.get(name) for r in rows}))
        found.setdefault(model, {}).update({r.id: r.display_name for r in records})
    return found


def component(row):
    """The lines of one change of a component or by-product: one per field that changed."""
    action = direct.word("mrp_eco_bom_change", row, "change_type", ACTIONS, "update")
    was = amount(row.get("old_product_qty"), row.get("old_uom_id"))
    now = amount(row.get("new_product_qty"), row.get("new_uom_id"))
    if action != "update":
        return [
            (action, None, was if action == "remove" else None, now if action == "add" else None)
        ]
    steps, units = names["mrp.routing.workcenter"], names["uom.uom"]
    out = []
    if row.get("old_product_qty") != row.get("new_product_qty"):
        out.append((action, "product_qty", was, now))
    for field, names_ in (("uom_id", units), ("operation_id", steps)):
        name = field if field == "operation_id" else "product_uom_id"
        old, new = row.get(f"old_{field}"), row.get(f"new_{field}")
        if old != new:
            out.append((action, name, names_.get(old), names_.get(new)))
    return out or [(action, None, was, now)]


def operation(row):
    """The lines of one change of an operation. Of a time only the difference was kept."""
    action = direct.word("mrp_eco_routing_change", row, "change_type", ACTIONS, "update")
    minutes, batch = row.get("upd_time_cycle_manual") or 0, row.get("upd_time_mode_batch") or 0
    center = names["mrp.workcenter"].get(row.get("workcenter_id"))
    if action != "update":
        return [(action, None, *((center, None) if action == "remove" else (None, center)))]
    out = [(action, "time_cycle_manual", None, f"{minutes:+g}")] if minutes else []
    out += [(action, "time_mode", None, row["upd_time_mode"])] if row.get("upd_time_mode") else []
    out += [(action, "time_mode_batch", None, f"{batch:+d}")] if batch else []
    return out or [(action, None, None, center)]


def load_lines(ids):
    lines = []
    for table, read in (("mrp_eco_bom_change", component), ("mrp_eco_routing_change", operation)):
        done = []
        for row in kept.rows(table):
            mine = ids.get(row.get("eco_id"))
            other = ids.get(row.get("rebase_id")) or ids.get(row.get("eco_rebase_id"))
            change = mine or other
            if not change:
                continue
            done.append(row["id"])
            if state[change] != "done":
                continue  # worked out again from the versions
            if read is component:
                kind = "byproduct" if row.get("byproduct_id") else "component"
                name = names["product.product"].get(row.get("product_id"))
            else:
                kind = "operation"
                name = names["mrp.routing.workcenter"].get(row.get("operation_id"))
            direct.add("line", not name)
            for action, field, old, new in read(row):
                lines.append(
                    {
                        "change_id": change,
                        "side": "ours" if mine else "theirs",
                        "sequence": len(lines),
                        "kind": kind,
                        "action": action,
                        "name": name,
                        "field_name": field,
                        "old_value": old,
                        "new_value": new,
                        **direct.log(row),
                    }
                )
        direct.carried(table, done)
    direct.insert("pan_plm_change_line", lines)


# -- what an open change changes -------------------------------------------------------------


def pair(old, new, *keys):
    """{new record: the one it is a copy of}. What is most alike first; among equals in order."""
    found, left = {}, list(old)
    for key in keys:
        for record in new:
            if record in found:
                continue
            same = next((o for o in left if key(o) == key(record)), None)
            if same is not None:
                found[record] = same
                left.remove(same)
    return found


def part(line):
    return line.product_id.id, line.operation_id.name or ""


def pairs_of(bom, new):
    found = pair(
        bom.operation_ids,
        new.operation_ids,
        lambda o: (o.name, o.workcenter_id.id, o.sequence, o.active),
        lambda o: (o.name, o.workcenter_id.id),
        lambda o: o.name,
    )
    steps = dict(found)
    for field in ("bom_line_ids", "byproduct_ids"):
        found |= pair(
            bom[field],
            new[field],
            lambda r: (*part(r), r.product_qty, r.product_uom_id.id),
            lambda r: (*part(r), r.sequence),
            part,
            lambda r: r.product_id.id,
        )
    if "pan_origin_ref" in env.get("pan.quality.point", env[CHANGE])._fields:
        for copy, origin in steps.items():
            found |= pair(
                origin.pan_point_ids,
                copy.pan_point_ids,
                lambda p: (p.title, p.test_type, p.sequence),
                lambda p: p.title,
            )
    return found


def load_documents(ids):
    """A design file of a change is on it with its messages (kept.chatter). Here it also says which
    file it is a copy of; there that was its attachment."""
    changes = list(ids.values())
    cr.execute(
        "SELECT d.id, a.res_id FROM product_document d JOIN ir_attachment a "
        "ON a.id = d.ir_attachment_id WHERE a.res_model = %s AND a.res_id = ANY(%s)",
        (CHANGE, changes),
    )
    of = dict(cr.fetchall())
    origin = {}
    if "origin_attachment_id" in kept.columns("product_document"):
        origin = {r["id"]: r["origin_attachment_id"] for r in kept.rows("product_document")}
        kept.carried("product_document", of)
    cr.execute(
        "SELECT d.ir_attachment_id, d.id, a.res_model LIKE 'product.%%' FROM product_document d "
        "JOIN ir_attachment a ON a.id = d.ir_attachment_id WHERE a.id = ANY(%s)",
        ([i for i in origin.values() if i],),
    )
    there = {file: (document, own) for file, document, own in cr.fetchall()}
    for document, change in of.items():
        copied, own = there.get(origin.get(document), (0, False))
        cr.execute(
            "UPDATE product_document SET attached_on_mrp = 'bom', pan_change_id = %s, "
            "pan_origin_ref = %s, pan_of_product = %s WHERE id = %s",
            (change, copied, own, document),
        )
    env.invalidate_all()


def files_of(change):
    """The files an open change starts from. One it has no copy of would be taken out when the
    change is applied, and nobody asked for that."""
    current = change._current_documents()
    copied = set(change._own_documents().mapped("pan_origin_ref"))
    missing = current.filtered(lambda d: d.id not in copied)
    if missing:
        copies = missing._pan_copy(change, company_id=change.company_id.id)
        kept.made("product.document", copies.ids, "a design file on an open change")
        kept.made("ir.attachment", copies.ir_attachment_id.ids, "a design file on an open change")
        direct.add("file", len(copies))
    return env["pan.plm.snapshot"]._take_documents(current)


def open_changes(ids):
    """What the app has beside an open change, as Start and entering a stage would make it."""
    changes = env[CHANGE].browse(ids.values()).filtered(lambda c: c.state in ("draft", "progress"))
    keep_activities(changes)  # before the app asks anybody again, as it does for a new file
    for change in changes.filtered("new_bom_id"):
        for copy, origin in pairs_of(change.bom_id, change.new_bom_id).items():
            cr.execute(
                f'UPDATE "{copy._table}" SET pan_origin_ref = %s WHERE id = %s',
                (origin.id, copy.id),
            )
        env.invalidate_all()
    for change in changes.filtered(lambda c: c.state == "progress"):
        base = env["pan.plm.snapshot"]._take(change.bom_id)
        base["document"] = files_of(change)
        cr.execute("UPDATE pan_plm_change SET base = %s WHERE id = %s", (Json(base), change.id))
    env.invalidate_all()
    for name in ("line_ids", "conflict_line_ids", "has_conflict", "fingerprint"):
        env.add_to_compute(env[CHANGE]._fields[name], changes)
    env.flush_all()
    # An answer was given to what the change is now: Enterprise does not say what they saw.
    cr.execute(
        "UPDATE pan_plm_approval a SET fingerprint = c.fingerprint FROM pan_plm_change c "
        "WHERE c.id = a.change_id AND a.answer IS NOT NULL"
    )
    env.invalidate_all()
    changes._enter_stage()
    env.flush_all()


def keep_activities(changes):
    """Who has to approve keeps the activity that asked it: Enterprise's kind of it is gone."""
    ours = env.ref("pan_plm.activity_approve").id
    for change in changes.filtered(lambda c: c.state == "progress"):
        waits = change.approval_ids.filtered(lambda a: not a.answer).role_id
        people = env["res.users"].union(*map(change._approvers, waits))
        for user in people:
            mine = change.activity_ids.filtered(lambda a, u=user: a.user_id == u)
            mine = mine.filtered(lambda a: not a.activity_type_id)[:1]
            cr.execute(
                "UPDATE mail_activity SET activity_type_id = %s, automated = true "
                "WHERE id = ANY(%s)",
                (ours, mine.ids),
            )
    env.invalidate_all()


if kept.has("mrp_eco") and direct.once("plm.changes"):
    from psycopg2.extras import Json

    types, stages = direct.map("mrp.eco.type"), direct.map("mrp.eco.stage")
    tags, roles = direct.map("mrp.eco.tag"), direct.map("mrp.eco.approval.template")
    first_company = env["res.company"].search([], limit=1).id
    cr.execute("SELECT id, pan_version FROM mrp_bom")
    versions = dict(cr.fetchall())
    cr.execute("SELECT id, pan_version FROM product_template")
    products, placed = dict(cr.fetchall()), []
    ids = load_changes()
    load_approvals(ids)
    cr.execute("SELECT id, state FROM pan_plm_change")
    state = dict(cr.fetchall())
    changed = kept.rows("mrp_eco_bom_change")
    names = names_of(
        changed, product_id="product.product", old_uom_id="uom.uom",
        new_uom_id="uom.uom", old_operation_id="mrp.routing.workcenter",
        new_operation_id="mrp.routing.workcenter",
    )  # fmt: skip
    routing = kept.rows("mrp_eco_routing_change")
    for model, more in names_of(
        routing, operation_id="mrp.routing.workcenter", workcenter_id="mrp.workcenter"
    ).items():
        names.setdefault(model, {}).update(more)
    load_lines(ids)
    load_documents(ids)
    open_changes(ids)
    kept.unplaced("mrp_eco", KNOWN.split(), "PLM: an engineering change")
    env.invalidate_all()
    direct.say()
