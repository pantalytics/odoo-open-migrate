"""What an Enterprise database left behind on its way to Community (enterprise.py).

`left_behind` names every model that only Enterprise's modules had and that held
records, with how many: the list of what to bring over by hand or with an app.
Counts and model names, never a value.

For the quality checks, records an Enterprise module loaded and that stay
(`enterprise.goes`) count as the customer's on both sides: their xml id is gone
in `work`. What hangs on a model that left (chatter, files) left with it, and is
in the list instead of failing check 1.
"""

import re

from . import enterprise

_NAME = re.compile(r"^[a-z0-9_]+$")
_MODEL = re.compile(r"^[a-z0-9_.]+$")

# Rows without an xml id that go because what they stand on is Enterprise's (SQL on the
# row `t` in `ref`): the payment method, the model an alias makes records of, the screen
# a button is on, the chatter a mail was sent for, the page a menu item of a website opens.
_LEAVES = (
    "SELECT 1 FROM ir_model_data d WHERE d.module IN ({{leaving}}) "
    "AND d.model = '{model}' AND d.res_id = {id}"
)
_ON_DEAD_MESSAGE = (
    "EXISTS (SELECT 1 FROM mail_message m WHERE m.id = t.mail_message_id AND m.model IN ({dead}))"
)
GONE_WITH = {
    "account.payment.method.line": (
        f"EXISTS ({_LEAVES.format(model='account.payment.method', id='t.payment_method_id')})"
    ),
    "ir.embedded.actions": "t.parent_res_model IN ({dead})",
    "mail.alias": (
        "EXISTS (SELECT 1 FROM ir_model m WHERE m.model IN ({dead}) "
        "AND m.id IN (t.alias_model_id, t.alias_parent_model_id))"
    ),
    "mail.mail": _ON_DEAD_MESSAGE,
    "mail.notification": _ON_DEAD_MESSAGE,
    "website.menu": (
        "t.url NOT IN ('/', '#') AND EXISTS (SELECT 1 FROM website_menu o WHERE o.url = t.url "
        f"AND EXISTS ({_LEAVES.format(model='website.menu', id='o.id')}))"
    ),
}


def _in(names) -> str:
    return ", ".join(f"'{n}'" for n in sorted(names))


def keeps_sql(leaving, module: str, model: str) -> str:
    """SQL to add to "an installed module owns it": not when the module leaves and the
    record stays. `module` and `model` are SQL for the xml id's module and model."""
    names = [n for n in leaving if _NAME.match(n)]
    if not names:
        return ""
    return f" AND NOT ({module} IN ({_in(names)}) AND NOT {enterprise.goes_sql(model)})"


def only(where: str, leaving) -> str:
    """A filter of `compare_data.ONLY` with its {KEEPS} filled in."""
    return where.replace("{KEEPS}", keeps_sql(leaving, "md.module", "md.model"))


def went_along(cmp, model: str, gone: set[int]) -> set[int]:
    """Of `gone`, the rows that cannot be without something of Enterprise's that left."""
    names = [n for n in cmp.leaving if _NAME.match(n)]
    if not names or model not in GONE_WITH or not gone:
        return set()
    where = GONE_WITH[model].format(leaving=_in(names), dead=_in(cmp.dead()) or "''")
    ids = ", ".join(str(int(i)) for i in sorted(gone))
    table = model.replace(".", "_")
    rows = cmp.q("ref", f'SELECT t.id FROM "{table}" t WHERE t.id IN ({ids}) AND ({where})')
    return {r["id"] for r in rows}


def not_on_dead(cmp, column: str) -> str:
    """SQL to add to a filter: the row `t` hangs on no model that left with Enterprise."""
    dead = cmp.dead()
    return f" AND coalesce(t.{column}, '') NOT IN ({_in(dead)})" if dead else ""


def dead_models(cmp) -> set[str]:
    """Models of `ref` that only modules that leave have."""
    names = [n for n in cmp.leaving if _NAME.match(n)]
    if not names:
        return set()
    of = "FROM ir_model_data d WHERE d.model = 'ir.model' AND d.res_id = m.id"
    rows = cmp.q(
        "ref",
        "SELECT m.model FROM ir_model m WHERE m.state = 'base' "
        f"AND EXISTS (SELECT 1 {of} AND d.module IN ({_in(names)})) "
        f"AND NOT EXISTS (SELECT 1 {of} AND d.module NOT IN ({_in(names)}))",
    )
    return {r["model"] for r in rows if _MODEL.match(r["model"])}


def left_behind(cmp) -> list[dict]:
    """[{model, name, records}] of the models that left with records in them, most first."""
    dead = cmp.dead() & cmp.models("ref")
    if not dead:
        return []
    names = {
        r["model"]: r["name"]
        for r in cmp.q(
            "ref",
            "SELECT model, coalesce(name->>'en_US', model) AS name FROM ir_model "
            f"WHERE model IN ({_in(dead)})",
        )
    }
    out = []
    for model in sorted(dead):
        rows = cmp.q("ref", f'SELECT count(*) AS n FROM "{model.replace(".", "_")}"')
        if rows and rows[0]["n"]:
            out.append({"model": model, "name": names[model], "records": rows[0]["n"]})
    return sorted(out, key=lambda r: (-r["records"], r["model"]))
