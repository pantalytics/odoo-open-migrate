# Runs in `odoo shell` on the target version, after the load scripts (kept.py in front).
# A field the customer made (Studio's, or by hand) on a model of Enterprise, or to one, went
# with that model. Where the open app has the record now, the field is made again on it, with
# its name, type, choices and value. What cannot be made again stays in the export and in the
# report: one that was worked out by a formula, or that leans on something that is not here.
import json

from odoo.tools import mute_logger
from psycopg2.extras import Json, execute_values

env, cr = kept.env, kept.cr
Field = env["ir.model.fields"].sudo().with_context(lang=None)
PLAIN = [
    "help",
    "readonly",
    "size",
    "translate",
    "company_dependent",
    "copied",
    "index",
    "tracking",
    "group_expand",
    "sanitize",
    "currency_field",
]
LAST = {"monetary": 1, "one2many": 2}  # these need another field to be there

cr.execute(
    "SELECT model, name, ttype, relation, label, link, link_from, link_to, own "
    "FROM oom_enterprise.fields WHERE state = 'manual' AND own IS NOT NULL "
    # the questions of a worksheet: loads/worksheets.py
    "AND model NOT IN (SELECT model FROM oom_enterprise.asked) ORDER BY model, name"
)
todo = [dict(zip([c.name for c in cr.description], row, strict=True)) for row in cr.fetchall()]
cr.execute("SELECT model, new_model, count(*) FROM oom_enterprise.moved GROUP BY 1, 2 ORDER BY 3")
became = {old: new for old, new, _n in cr.fetchall()}  # the one most of them are, comes last
cr.execute("SELECT model FROM oom_enterprise.tables WHERE kind = 'table'")
gone = {model for (model,) in cr.fetchall()}


def now(model):
    """The model that has these records here, or None."""
    here = became.get(model) if model in gone else model
    return here if here in env and not env[here]._abstract and not env[here]._transient else None


def english(value):
    return kept.text(json.dumps(value) if isinstance(value, dict) else value)


def values_of(field):
    """What to make the field with, or None when it cannot be made here."""
    own, model, relation = field["own"], now(field["model"]), field["relation"]
    if not model or own.get("compute") or own.get("related"):
        return None
    if field["name"] in env[model]._fields or (relation and not now(relation)):
        return None
    out = {
        "model_id": env["ir.model"]._get_id(model), "name": field["name"], "state": "manual",
        "ttype": field["ttype"], "field_description": field["label"] or field["name"],
        "relation": now(relation) if relation else False, "store": True,
    }  # fmt: skip
    for name in PLAIN:
        if own.get(name) and name in Field._fields:
            out[name] = english(own[name]) if name == "help" else own[name]
    if "translate" in out and not isinstance(out["translate"], str):  # yes or no before 19.0
        out["translate"] = "html_translate" if field["ttype"] == "html" else "standard"
    if field["ttype"] == "selection":
        out["selection_ids"] = [
            (0, 0, {"value": value, "name": english(name) or value, "sequence": n})
            for n, (value, name) in enumerate(own.get("selection") or [])
        ]
    if field["ttype"] == "one2many":
        out["relation_field"] = own.get("relation_field")
    if own.get("domain") not in (None, "", "[]") and relation == out["relation"]:
        out["domain"] = own["domain"]
    if own.get("on_delete") in ("cascade", "restrict"):
        out["on_delete"] = own["on_delete"]
    return out


def make(field, values):
    try:
        with cr.savepoint(), mute_logger("odoo.sql_db"):
            made = Field.create(values)
            env.flush_all()
    except Exception as exc:
        print(f"oom: own field {field['model']}.{field['name']}: {type(exc).__name__}: {exc}")
        env.invalidate_all()
        env.registry._setup_models__(cr)  # as the database has them again
        return False
    kept.translate(made, "field_description", json.dumps(field["own"].get("field_description")))
    return True


def ids_now(model, ids):
    """{old id: the record here} of one of the models above."""
    here = kept.now({(model, i) for i in ids})
    return {old: new for (_m, old), (to, new) in here.items() if to == now(model)}


def pointed(field, value):
    """The ids a value holds: one, or one per company."""
    if field["ttype"] == "reference":
        model, _comma, i = str(value).partition(",")
        return [(model, int(i))] if i.isdigit() else []
    some = value.values() if isinstance(value, dict) else [value]
    return [(field["relation"], i) for i in some if i]


def fill(field):
    """The values, on the records that are here: how many got one."""
    model, name, ttype = now(field["model"]), field["name"], field["ttype"]
    source, table = field["model"].replace(".", "_"), env[model]._table
    if ttype == "many2many":
        pairs = kept.linked(field["model"], name)
        left = ids_now(field["model"], pairs)
        right = ids_now(field["relation"], {i for some in pairs.values() for i in some})
        rows = [(left[a], right[b]) for a in left for b in pairs[a] if b in right]
        f = env[model]._fields[name]
        into = f'"{f.relation}" ("{f.column1}", "{f.column2}")'
        execute_values(cr._obj, f"INSERT INTO {into} VALUES %s ON CONFLICT DO NOTHING", rows)
        return len({a for a, _b in rows})
    if ttype == "one2many":
        return 0  # the other side has them
    if ttype == "binary" and env[model]._fields[name].attachment:
        cr.execute(
            "SELECT id, res_id FROM ir_attachment WHERE res_field = %s AND res_model = ANY(%s)",
            (name, [f"oom:{field['model']}", field["model"]]),
        )
        files = cr.fetchall()
        here = ids_now(field["model"], {rid for _i, rid in files})
        rows = [(i, model, here[rid]) for i, rid in files if rid in here]
        execute_values(
            cr._obj,
            "UPDATE ir_attachment a SET res_model = v.model, res_id = v.rid "
            "FROM (VALUES %s) v(id, model, rid) WHERE a.id = v.id",
            rows,
        )
        return len(rows)
    source = f"{source}_columns" if kept.has(f"{source}_columns") else source
    if name in kept.columns(source):
        cr.execute(f'SELECT id, "{name}" FROM {kept._from(source)} WHERE "{name}" IS NOT NULL')
        old = dict(cr.fetchall())
    else:  # up to 17.0 a value per company is a row of its own
        old = {i: found[name] for i, found in kept.properties(field["model"], [name]).items()}
    old = {i: v for i, v in old.items() if v is not False}
    here = ids_now(field["model"], old)
    if field["model"] not in gone:
        kept.carried(source, here)
    if ttype in ("many2one", "reference"):
        refs = kept.now({ref for value in old.values() for ref in pointed(field, value)})

        def new(value):
            found = [refs.get(ref) for ref in pointed(field, value)]
            if ttype == "reference":
                return "{},{}".format(*found[0]) if found and found[0] else None
            if isinstance(value, dict):
                to = {c: refs.get((field["relation"], i)) for c, i in value.items() if i}
                return {c: ref[1] for c, ref in to.items() if ref} or None
            return found[0][1] if found and found[0] else None

        old = {i: new(value) for i, value in old.items()}
    rows = [
        (here[i], Json(v) if isinstance(v, (dict, list)) else v)
        for i, v in old.items()
        if i in here and v is not None
    ]
    kind = env[model]._fields[name].column_type[1]
    execute_values(
        cr._obj,
        f'UPDATE "{table}" t SET "{name}" = v.value::{kind} FROM (VALUES %s) v(id, value) '
        "WHERE t.id = v.id",
        rows,
        page_size=1000,
    )
    return len(rows)


for field in sorted(todo, key=lambda f: LAST.get(f["ttype"], 0)):
    values = values_of(field)
    if values is None or not make(field, values):
        continue
    n = fill(field)
    env.invalidate_all()
    cr.execute("UPDATE oom_enterprise.fields SET state = 'here' WHERE model = %s AND name = %s",
               (field["model"], field["name"]))  # fmt: skip
    label = f"{field['label'] or field['name']} ({field['name']})"
    text = f"Your own field {label} is on {env[now(field['model'])]._description} now"
    if field["ttype"] != "one2many":
        text += f", with its value on {n} record{'s' * (n != 1)}. Put it on the screen where you"
        text += " want it"
    kept.note(f"{text}.")
    if field["own"].get("required"):
        kept.note(f"Your own field {label} was required. It is not now.")
kept.done()
