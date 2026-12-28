"""Rules of Data Cleaning into Open Data Cleaning (`pan_data_cleaning`).

A rule to find duplicates compares one or more fields. Here all lines of a rule have to be the
same. Whether they had to in the backup is not documented, so a rule with several lines comes
switched off, for a person to look at. Nothing is ever merged or changed by itself.
"""

env = env(context={**env.context, "active_test": False}, su=True)
cr = env.cr
KINDS = {"res.partner", "product.template"}
MATCH = {"exact": ("exact",), "loose": ("accent", "insensitive")}
ACTION = {
    "phone": ("phone",),
    "upper": ("upper", "all uppercase"),
    "lower": ("lower", "all lowercase"),
    "name": ("first",),
}


def fields_here(ids):
    """{id: the field}: of a kind there are rules for."""
    found = env["ir.model.fields"].browse(sorted({i for i in ids if i})).exists()
    return {f.id: f for f in found if f.model in KINDS}


def ours_to(model, parent=None):
    """The tables of the Enterprise modules that point to `ir.model.fields`, and to `parent`."""
    cr.execute(
        f"SELECT name FROM {kept.SCHEMA}.tables WHERE kind = 'table' "
        "AND (module LIKE 'data\\_merge%%' OR module LIKE 'data\\_cleaning%%') ORDER BY name"
    )
    out = []
    for (name,) in cr.fetchall():
        shape = Shape(name, "Data Cleaning")
        at = shape.column("many2one", relation="ir.model.fields")
        if at and shape.column("selection", *model):
            out.append((shape, at))
    return out[0] if len(out) == 1 else (None, None)


def create(model, values):
    """None when the app refuses it."""
    try:
        with cr.savepoint():
            return env[model].create(values)
    except Exception:
        env.invalidate_all()
        return None


def duplicates():
    lines, at = ours_to(("Match If",))
    if not lines:
        kept.note("Data Cleaning: the rules for duplicates were not recognised. Make them again.")
        return
    how = lines.column("selection", "Match If")
    parents = {rel for n, t, rel, _l in lines.fields if t == "many2one" and n in lines.columns}
    parents = [p for p in parents if p and kept.has(p.replace(".", "_")) and p != "ir.model.fields"]
    if len(parents) != 1:
        kept.note("Data Cleaning: the rules for duplicates were not recognised. Make them again.")
        return
    up = lines.column("many2one", relation=parents[0])
    rules = Shape(parents[0].replace(".", "_"), "Data Cleaning")
    name, domain = rules.column("char", "Name"), rules.column(("char", "text"), "Domain")
    rows, by, done, left, off = kept.todo(lines.table), {}, [], 0, 0
    known = fields_here(r[at] for r in rows)
    for row in rows:
        by.setdefault(row[up], []).append(row)
    for rule in kept.todo(rules.table):
        some = by.get(rule["id"], [])
        if not some:
            continue
        models = {known[r[at]].model if r[at] in known else None for r in some}
        matches = [one_of(r.get(how), MATCH) for r in some]
        if len(models) != 1 or None in models or None in matches:
            left += 1
            continue
        alone = len(some) == 1
        new = create("pan.duplicate.rule", {
            "name": kept.text(rule.get(name)) or known[some[0][at]].field_description,
            "res_model": models.pop(), "active": rule.get("active") is not False and alone,
            "domain": rule.get(domain) or "[]" if domain else "[]",
            "line_ids": [(0, 0, {"field_id": r[at], "match": m})
                         for r, m in zip(some, matches, strict=True)],
        })  # fmt: skip
        if not new:
            left += 1
            continue
        off += not alone
        done.append(rule["id"])
        kept.carried(lines.table, [r["id"] for r in some])
    kept.carried(rules.table, done)
    if off:
        kept.note(f"Data Cleaning: {off} rules compare several fields. Here all of them have to be "
                  "the same, so look at them and switch them on.")  # fmt: skip
    if left:
        kept.note(f"Data Cleaning: {left} rules for duplicates have no place: they are not "
                  "about contacts or products, or compare in another way.")  # fmt: skip


def formats():
    lines, at = ours_to(("Action",))
    if not lines:
        kept.note("Data Cleaning: the rules for formats were not recognised. Make them again.")
        return
    what = lines.column("selection", "Action")
    trim, case = lines.column("selection", "Trim"), lines.column("selection", "Case")
    rows, done, left, Rule = kept.todo(lines.table), [], 0, env["pan.format.rule"]
    known = fields_here(r[at] for r in rows)
    for row in rows:
        said = " ".join(str(row.get(n) or "") for n in (what,))
        if "trim" in said and trim:
            action = "spaces" if one_of(row.get(trim), {"x": ("superfluous",)}) else None
        elif "case" in said and case:
            action = one_of(row.get(case), ACTION)
        else:
            action = one_of(said, ACTION)
        field = known.get(row[at])
        if field and action:
            values = {"res_model": field.model, "field_id": field.id, "action": action}
            here = Rule.search([(k, "=", v) for k, v in values.items()])  # the app has some itself
            field = here or create("pan.format.rule", values)
        if field and action:
            done.append(row["id"])
        else:
            left += 1
    kept.carried(lines.table, done)
    if left:
        kept.note(f"Data Cleaning: {left} rules for formats have no place here: another "
                  "kind of record, field or action.")  # fmt: skip


duplicates()
formats()
