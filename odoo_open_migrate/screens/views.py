# After paths.py, in the same `odoo shell`. Every active screen is put together and checked the
# way Odoo does when somebody opens it. Where one of the customer's own views no longer fits,
# the parts that do stay, or it is switched off: then the screen opens. Its old text stays in
# the database as a switched off copy, so nothing somebody made is thrown away.
from lxml import etree

out = {"views": [], "actions": [], "refs": [], "pages": [], "looked": {}}
OWN = (
    "NOT EXISTS (SELECT 1 FROM ir_model_data d JOIN ir_module_module m ON m.name = d.module "
    "WHERE d.model = %s AND d.res_id = t.id AND d.module <> 'studio_customization' "
    "AND d.module = ANY(%s))"
)
# An app without code for this version counts as nobody's: what it left behind may be mended.
LOADED = sorted(env.registry._init_modules)
KEPT_NAME = " (before the upgrade)"


def own(model, table):
    cr.execute(f"SELECT t.id FROM {table} t WHERE {OWN}", (model, LOADED))
    return {i for (i,) in cr.fetchall()}


class Undo(Exception):
    """Raised at the end of a look, so nothing it wrote is kept."""


def reason(exc):
    """Why a view does not fit, as a fixed word: the text of the error can hold anything."""
    text = str(exc)
    if "cannot be located" in text or "t be located" in text:
        return "place"
    if "does not exist" in text:
        return "field"
    return "other"


def problem(view):
    """None when the view opens, else why not."""
    try:
        with cr.savepoint():
            view._check_xml()
            if view.type != "qweb" and view.model:
                env[view.model].get_view(view.id, view.type)
            raise Undo
    except Undo:
        return None
    except Exception as exc:
        env.invalidate_all()
        return reason(exc)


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


def prune(node, model, gone):
    """Take out the fields `model` does not have; what marks a place (`position=`) stays."""
    fields = env[model]._fields if model in env else {}
    for child in list(node):
        if not isinstance(child.tag, str):
            continue
        inner = model
        if child.tag == "field" and not child.get("position"):
            field = fields.get(child.get("name"))
            if field is None:
                gone.append({"model": model, "field": child.get("name")})
                node.remove(child)
                continue
            inner = field.comodel_name if field.relational else model
        elif child.tag == "label" and child.get("for") and child.get("for") not in fields:
            node.remove(child)
            continue
        prune(child, inner, gone)


def anchors(root, model):
    """The fields a view hangs its parts on (`//field[@name='mobile']`) that are not there."""
    found = []
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        names = re.findall(r"@name=['\"](\w+)['\"]", node.get("expr") or "")
        if node.tag == "field" and node.get("position"):
            names.append(node.get("name"))
        for name in names:
            there = model in env and name in env[model]._fields
            if not there and name in GONE.get(model, ()):
                found.append({"model": model, "field": name})
    return found


def rewritten(view):
    """The view in the new version's words (modern.py) opens, with nothing left out."""
    root = etree.fromstring(view.with_context(lang=None).arch_db)
    if not modern(root) or not fits(view, etree.tostring(root, encoding="unicode")):
        return False
    return not problem(view)


def adjusted(view, gone):
    """Take out what no longer fits; False when nothing of the view does."""
    root = etree.fromstring(view.with_context(lang=None).arch_db)
    modern(root)
    gone += anchors(root, view.model)
    if view.model in env:
        prune(root, view.model, gone)
    if fits(view, etree.tostring(root, encoding="unicode")):
        return root.tag != "data" or any(isinstance(p.tag, str) for p in root)
    if not view.inherit_id:
        return False
    parts = list(root) if root.tag == "data" else [root]
    good = []
    for part in [etree.tostring(p, encoding="unicode") for p in parts if isinstance(p.tag, str)]:
        if fits(view, f"<data>{''.join([*good, part])}</data>"):
            good.append(part)
    return bool(good)


def switch(ids, on):
    cr.execute("UPDATE ir_ui_view SET active = %s WHERE id = ANY(%s)", (on, list(ids)))
    env.invalidate_all()
    env.registry.clear_cache()


def keep_copy(view_id):
    """The view as it was, switched off, beside the one that is changed."""
    cr.execute(
        "SELECT string_agg(quote_ident(column_name), ', ') FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'ir_ui_view' "
        "AND column_name NOT IN ('id', 'name', 'active', 'key')"
    )
    columns = cr.fetchone()[0]
    cr.execute(
        f"INSERT INTO ir_ui_view (name, active, {columns}) SELECT name || %s, false, {columns} "
        "FROM ir_ui_view WHERE id = %s RETURNING id",
        (KEPT_NAME, view_id),
    )
    return cr.fetchone()[0]


def tree(root):
    """The active extensions of a view, nearest first, by priority."""
    cr.execute(
        "WITH RECURSIVE t AS (SELECT id, 0 AS depth, priority FROM ir_ui_view WHERE id = %s "
        "UNION ALL SELECT v.id, t.depth + 1, v.priority FROM ir_ui_view v JOIN t "
        "ON v.inherit_id = t.id WHERE v.active AND t.depth < 50) "
        "SELECT id FROM t ORDER BY depth, priority, id",
        (root.id,),
    )
    return [i for (i,) in cr.fetchall()]


def above(view):
    ids = []
    while view.inherit_id:
        view = view.inherit_id
        ids.append(view.id)
    return ids


def tell(view, what, why, gone):
    parent = view.inherit_id
    said = {
        "id": view.id, "name": view.name, "model": view.model or "", "type": view.type,
        "on": parent.xml_id or parent.name if parent else "", "what": what, "why": why,
        "missing": [g for i, g in enumerate(gone) if g not in gone[:i]],
    }  # fmt: skip
    out["views"].append(said)


def repair(root, theirs):
    """The customer's own views on this screen off, then back one by one, each as far as it
    fits. What does not open without any of them is not theirs: that is told as it is."""
    mine = [i for i in tree(root) if i in theirs]
    if not mine:
        tell(root, "broken", problem(root), [])
        return
    switch(mine, False)
    if root.id not in mine and (why := problem(root)):
        switch(mine, True)
        tell(root, "broken", why, [])
        return
    for view in env["ir.ui.view"].browse(mine):
        switch(view.ids, True)
        why = problem(view)
        if not why:
            continue
        gone, copy = [], keep_copy(view.id)
        cr.execute("SELECT arch_db::text FROM ir_ui_view WHERE id = %s", (view.id,))
        old = cr.fetchone()[0]
        what = "rewritten" if rewritten(view) else None
        if what is None:
            cr.execute("UPDATE ir_ui_view SET arch_db = %s::jsonb WHERE id = %s", (old, view.id))
            env.invalidate_all()
            what = "adjusted" if adjusted(view, gone) and not problem(view) else None
        if what:
            tell(view, what, why, gone)
            out["views"][-1]["copy"] = copy
            continue
        # Nothing of it fits: the view itself is the copy that keeps the text.
        cr.execute("DELETE FROM ir_ui_view WHERE id = %s", (copy,))
        cr.execute("UPDATE ir_ui_view SET arch_db = %s::jsonb WHERE id = %s", (old, view.id))
        switch(view.ids, False)
        tell(view, "switched off", why, gone)


def views():
    theirs = own("ir.ui.view", "ir_ui_view")
    View = env["ir.ui.view"]
    cr.execute(
        "SELECT id FROM ir_ui_view WHERE active AND (inherit_id IS NULL OR mode = 'primary') "
        "ORDER BY inherit_id NULLS FIRST, id"
    )
    roots = [i for (i,) in cr.fetchall()]
    for i in roots:
        view = View.browse(i)
        if view.model and view.type != "qweb" and view.model not in env:
            if i in theirs:
                switch([i], False)
                tell(view, "switched off", "model", [{"model": view.model, "field": None}])
            continue
        if problem(view) is None:
            continue
        # A primary view on another one breaks with it: that one was mended before this.
        repair(view, theirs)
    # An own view on one that is not active, or on nothing any more, is never read by a screen.
    out["looked"]["views"] = len(roots)
    env.flush_all()
    cr.commit()


def actions():
    """Every menu's screen: its views as the browser asks for them, and one record in them."""
    cr.execute("SELECT id, action FROM ir_ui_menu WHERE active AND action LIKE 'ir.actions.act_w%'")
    menus, seen, theirs = cr.fetchall(), set(), own("ir.actions.act_window", "ir_act_window")
    for menu_id, action in menus:
        action_id = int(action.split(",")[1])
        if action_id in seen:
            continue
        seen.add(action_id)
        record = env["ir.actions.act_window"].browse(action_id)
        if not record.exists():
            why = "action"
        elif record.res_model not in env:
            why = "model"
        else:
            why = opens(record)
        if why:
            menu = env["ir.ui.menu"].browse(menu_id)
            out["actions"].append(
                {"id": action_id, "name": menu.complete_name, "why": why,
                 "model": record.res_model if why != "action" else "", "own": action_id in theirs}
            )  # fmt: skip
    out["looked"]["menus"] = len(seen)


def opens(action):
    try:
        with cr.savepoint():
            model = env[action.res_model]
            wanted = [*action.views, (action.search_view_id.id, "search")]
            found = model.get_views(wanted, {"toolbar": True})["views"]
            for kind in ("list", "tree", "kanban"):
                if kind not in found or model._abstract:
                    continue
                arch = etree.fromstring(found[kind]["arch"])
                names = {n.get("name") for n in arch.iterfind(".//field")} & set(model._fields)
                model.search([], limit=1).read(sorted(names))
            raise Undo
    except Undo:
        return None
    except Exception as exc:
        env.invalidate_all()
        return reason(exc)
