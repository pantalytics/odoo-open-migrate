# After views.py. What a person set up that runs or filters, or changed in what a module
# shipped: does it name a model or a field this Odoo does not have and the old one had?


def went(missing):
    """Whether the source did have it: what was missing before the upgrade is not news, and a
    template can ask for a field that only another app adds."""
    if missing.get("template"):
        return True
    fields = GONE.get(missing["model"])
    return fields is not None and (missing["field"] is None or missing["field"] in fields)


def tell_ref(kind, record_id, name, model, missing, is_own):
    missing = [m for m in missing if went(m)]
    if missing:
        out["refs"].append(
            {"kind": kind, "id": record_id, "name": str(name), "model": model or "",
             "missing": missing, "own": is_own}
        )  # fmt: skip


def rows(model, table, columns, where="true"):
    """The columns that table has, as dicts, with `own`; nothing when it is not there. What a
    module shipped and nobody changed is its author's, and is not looked at."""
    cr.execute("SELECT column_name FROM information_schema.columns WHERE table_name = %s", (table,))
    there = {c for (c,) in cr.fetchall()}
    if not there:
        return []
    names = ["id", "write_uid", *(c for c in columns if c in there)]
    cr.execute(f"SELECT {', '.join('t.' + n for n in names)} FROM {table} t WHERE {where}")
    found = [dict(zip(names, r, strict=True)) for r in cr.fetchall()]
    theirs = own(model, table)
    found = [{**dict.fromkeys(columns), **r, "own": r["id"] in theirs} for r in found]
    found = [r for r in found if r["own"] or (r["write_uid"] or 0) > 1]
    out["looked"][model] = len(found)
    return found


def plain(value):
    """A translated text in the first language it has."""
    if isinstance(value, dict):
        return value.get("en_US") or next(iter(value.values()), "")
    return value or ""


def every(value):
    return [v for v in value.values() if v] if isinstance(value, dict) else [value or ""]


def model_name(model_id):
    cr.execute("SELECT model FROM ir_model WHERE id = %s", (model_id,))
    return (cr.fetchone() or [""])[0]


def code_names(text, model):
    roots = dict.fromkeys(("record", "records", "model", "object"), model)
    return in_code(text, roots) or []


def server_actions():
    cr.execute("SELECT ir_actions_server_id, id FROM ir_cron")
    crons = dict(cr.fetchall())
    columns = ("name", "model_id", "model_name", "state", "code", "usage", "base_automation_id")
    for r in rows("ir.actions.server", "ir_act_server", columns):
        model = r["model_name"] or model_name(r["model_id"])
        if model not in env:
            missing = [{"model": model, "field": None}] if model else []
        else:
            missing = code_names(r["code"], model) if r["state"] == "code" else []
        kind = "cron" if r["id"] in crons else "automation" if r["base_automation_id"] else "action"
        name = plain(r["name"])
        if kind == "automation":  # the action itself is only called "Execute Code"
            name = env["base.automation"].browse(r["base_automation_id"]).name or name
        tell_ref(kind, crons.get(r["id"], r["id"]), name, model, missing, r["own"])


def automations():
    columns = ("name", "model_id", "filter_domain", "filter_pre_domain", "active")
    for r in rows("base.automation", "base_automation", columns, "t.active"):
        model = model_name(r["model_id"])
        missing = []
        for text in (r["filter_domain"], r["filter_pre_domain"]):
            missing += [m for m in in_domain(text, model) if m not in missing]
        tell_ref("automation", r["id"], plain(r["name"]), model, missing, r["own"])


def filters():
    for r in rows("ir.filters", "ir_filters", ("name", "model_id", "domain", "context", "sort")):
        model = r["model_id"]
        if model not in env:
            tell_ref("filter", r["id"], r["name"], model, [{"model": model, "field": None}], True)
            continue
        missing = in_domain(r["domain"], model) + in_context(r["context"], model)
        names = Names({})
        for part in re.findall(r"['\"]([\w.]+)(?: \w+)?['\"]", str(r["sort"] or "")):
            names.follow(model, part)
        tell_ref("filter", r["id"], plain(r["name"]), model, missing + names.missing, r["own"])


def templates():
    lines = ("subject", "email_from", "email_to", "partner_to", "email_cc", "reply_to", "lang")
    columns = ("name", "model", "body_html", "scheduled_date", *lines)
    for r in rows("mail.template", "mail_template", columns):
        model, missing = r["model"], []
        if not model:
            continue
        if model not in env:
            tell_ref("template", r["id"], plain(r["name"]), model,
                     [{"model": model, "field": None}], r["own"])  # fmt: skip
            continue
        for column in (*lines, "scheduled_date"):
            for text in every(r[column]):
                missing += in_text(text, {"object": model})
        for text in every(r["body_html"]):
            missing += body(text, model)
        missing = [m for i, m in enumerate(missing) if m not in missing[:i]]
        tell_ref("template", r["id"], plain(r["name"]), model, missing, r["own"])
    for r in rows("sms.template", "sms_template", ("name", "model", "body")):
        missing = [m for t in every(r["body"]) for m in in_text(t, {"object": r["model"]})]
        tell_ref("template", r["id"], plain(r["name"]), r["model"], missing, r["own"])


def body(text, model):
    try:
        root = etree.fromstring(f"<div>{text}</div>", etree.HTMLParser())
    except (etree.ParseError, ValueError):
        return []
    return in_template(root, {"object": model}) if root is not None else []


def custom_fields():
    cr.execute(
        "SELECT id, model, name, related, compute, depends, domain, relation FROM ir_model_fields "
        "WHERE state = 'manual'"
    )
    found = cr.fetchall()
    out["looked"]["ir.model.fields"] = len(found)
    for i, model, name, related, compute, depends, domain, relation in found:
        if model not in env:
            continue
        names = Names({})
        if related:
            names.follow(model, related)
        for path in (depends or "").split(",") if compute else ():
            names.follow(model, path.strip()) if path.strip() else None
        missing = names.missing
        if compute:
            missing = missing + (in_code(compute, {"self": model, "record": model}) or [])
        if relation and domain and relation in env:
            missing = missing + in_domain(domain, relation)
        if not missing and name not in env[model]._fields:
            missing = [{"model": relation or model, "field": None if relation else name}]
        missing = [m for n, m in enumerate(missing) if m not in missing[:n]]
        tell_ref("field", i, f"{model} {name}", model, missing, True)


def rules():
    for r in rows("ir.rule", "ir_rule", ("name", "model_id", "domain_force"), "t.active"):
        model = model_name(r["model_id"])
        if model in env:
            missing = in_domain(r["domain_force"], model)
            tell_ref("rule", r["id"], r["name"] or model, model, missing, r["own"])


def windows():
    columns = ("name", "res_model", "domain", "context")
    for r in rows("ir.actions.act_window", "ir_act_window", columns):
        model = r["res_model"]
        if model not in env:
            missing = [{"model": model, "field": None}]
        else:
            missing = in_domain(r["domain"], model)
        tell_ref("window", r["id"], plain(r["name"]), model, missing, r["own"])


def reports():
    """A report: its model, its template, and what the template takes from the document."""
    mine = own("ir.ui.view", "ir_ui_view")
    View = env["ir.ui.view"]
    for r in rows("ir.actions.report", "ir_act_report_xml", ("name", "model", "report_name",
                                                             "report_type")):  # fmt: skip
        if not str(r["report_type"]).startswith("qweb"):
            continue
        name, model = plain(r["name"]), r["model"]
        if model not in env:
            tell_ref("report", r["id"], name, model, [{"model": model, "field": None}], r["own"])
            continue
        found = View.search([("key", "=", r["report_name"])], limit=1)
        if not found:
            missing = [{"model": model, "field": None, "template": r["report_name"]}]
            tell_ref("report", r["id"], name, model, missing, r["own"])
            continue
        roots = {"docs": model, "doc": model, "o": model}
        missing, todo, seen = [], [found], set()
        while todo:
            view = todo.pop()
            if view.id in seen or len(seen) > 30:
                continue
            seen.add(view.id)
            try:
                root = etree.fromstring(view._get_combined_arch_text())
            except AttributeError:
                root = view._get_combined_arch()
            except Exception:
                continue
            # Only what a person made or changed: a module's own template is its author's.
            if any(i in mine for i in tree(view)):
                missing += [m for m in in_template(root, roots) if m not in missing]
            for node in root.iter():
                called = node.get("t-call") if isinstance(node.tag, str) else None
                if called and "{" not in called and not called.startswith("web."):
                    todo += list(View.search([("key", "=", called)], limit=1))
        tell_ref("report", r["id"], name, model, missing, r["own"])


def aliases():
    columns = ("alias_name", "alias_model_id", "alias_defaults")
    for r in rows("mail.alias", "mail_alias", columns, "t.alias_name IS NOT NULL"):
        model = model_name(r["alias_model_id"])
        try:
            defaults = ast.literal_eval(r["alias_defaults"] or "{}")
        except (SyntaxError, ValueError):
            continue
        if model in env and isinstance(defaults, dict):
            gone = [k for k in defaults if k not in env[model]._fields]
            missing = [{"model": model, "field": k} for k in gone]
            tell_ref("alias", r["id"], r["alias_name"], model, missing, r["own"])


def exports():
    cr.execute(
        "SELECT e.id, e.name, e.resource, json_agg(l.name) FROM ir_exports e "
        "JOIN ir_exports_line l ON l.export_id = e.id GROUP BY 1, 2, 3"
    )
    for i, name, model, paths in cr.fetchall():
        if model in env:
            names = Names({})
            for path in paths:
                names.follow(model, (path or "id").replace("/", "."))
            tell_ref("export", i, name, model, names.missing, True)


def look(part):
    """One kind that cannot be looked at does not hide the others."""
    try:
        with cr.savepoint():
            part()
    except Exception as exc:
        env.invalidate_all()
        out.setdefault("not_looked", []).append(f"{part.__name__}: {type(exc).__name__}")
