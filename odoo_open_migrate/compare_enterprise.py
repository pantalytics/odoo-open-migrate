"""Checks 1 and 5 after Enterprise went: the models that are on one side only, and the rows no
module owned that went because what they stand on is Enterprise's, or that came with a record
in an open app. Measured on a filled Enterprise 19.0 (docs/spikes/enterprise_to_community.md).
"""

import re

from .backup_dump import STUDIO

_NAME = re.compile(r"^[a-z0-9_]+$")
_MODEL = re.compile(r"^[a-z0-9_.]+$")

_LEAVES = (
    "SELECT 1 FROM ir_model_data d WHERE d.module IN ({{leaving}}) "
    "AND d.model = '{model}' AND d.res_id = {id}"
)
_ON_DEAD_MESSAGE = (
    "EXISTS (SELECT 1 FROM mail_message m WHERE m.id = t.mail_message_id AND m.model IN ({dead}))"
)
_ON_DEAD_MODEL = "EXISTS (SELECT 1 FROM ir_model m WHERE m.id = t.model_id AND m.model IN ({dead}))"
# SQL on the row `t` in `ref`: the payment method, the model an alias makes records of, the
# screen a button is on, the chatter a mail was sent for, the page a website's menu opens, the
# model an automation is on or its code works on (check 14 names those one by one).
GONE_WITH = {
    "account.payment.method.line": (
        f"EXISTS ({_LEAVES.format(model='account.payment.method', id='t.payment_method_id')})"
    ),
    "base.automation": _ON_DEAD_MODEL,
    "ir.actions.server.history": (
        "EXISTS (SELECT 1 FROM ir_act_server a JOIN ir_model m ON m.id = a.model_id "
        "WHERE a.id = t.action_id AND m.model IN ({dead}))"
    ),
    "ir.embedded.actions": "t.parent_res_model IN ({dead})",
    "mail.alias": (
        "EXISTS (SELECT 1 FROM ir_model m WHERE m.model IN ({dead}) "
        "AND m.id IN (t.alias_model_id, t.alias_parent_model_id))"
    ),
    "ir.model": "t.model IN ({dead})",
    "ir.model.access": _ON_DEAD_MODEL,
    "mail.mail": _ON_DEAD_MESSAGE,
    "mail.notification": _ON_DEAD_MESSAGE,
    "website.menu": (
        "t.url NOT IN ('/', '#') AND EXISTS (SELECT 1 FROM website_menu o WHERE o.url = t.url "
        f"AND EXISTS ({_LEAVES.format(model='website.menu', id='o.id')}))"
    ),
}
# The same on the row `t` in `work`, for what came with an open app.
CAME_WITH = GONE_WITH | {
    "ir.rule": _ON_DEAD_MODEL,
    "account.analytic.account": (
        "EXISTS (SELECT 1 FROM project_project p WHERE p.account_id = t.id "
        f"AND EXISTS ({_LEAVES.format(model='project.project', id='p.id')}))"
    ),
    "resource.resource": (
        "EXISTS (SELECT 1 FROM pan_appointment_resource p WHERE p.resource_id = t.id "
        f"AND EXISTS ({_LEAVES.format(model='pan.appointment.resource', id='p.id')}))"
    ),
}


# Their tables, when the target need not have them.
NEEDS = {
    "account.analytic.account": "project_project",
    "resource.resource": "pan_appointment_resource",
}


def one_sided(cmp, opened: set[str]) -> dict[str, set[str]]:
    """Per database the models whose messages and files are not compared.

    `ref`: what Enterprise's modules had and no module that stays (strip.sql takes those off),
    and the models that the designs of its worksheets made.
    An app built on Enterprise, or on such an app, may have gone too, or may have come along
    with new code: a model of its own is left out only when `work` does not have it.
    `work`: the same for the open apps in `opened`, against the models `ref` is compared on.
    """
    ref, work = _owners(cmp, "ref"), _owners(cmp, "work")
    gone, leaning = _of(cmp, "ref", ref, cmp.enterprise)
    new, built = _of(cmp, "work", work, opened)
    gone |= {m for m in worksheets(cmp) if m not in work}
    return {
        "ref": gone | (leaning - work.keys()),
        "work": (new | built) - (ref.keys() - gone),
    }


def worksheets(cmp) -> set[str]:
    """The model of each design of a worksheet, and of a list inside one. A customer's own model
    that is opened by itself is none of them, and has to be there after it."""
    if "worksheet" not in cmp.enterprise or "worksheet_template" not in cmp.tables("ref"):
        return set()
    rows = cmp.q(
        "ref",
        "WITH RECURSIVE s AS (SELECT m.model FROM worksheet_template t JOIN ir_model m "
        "ON m.id = t.model_id AND m.state = 'manual' UNION SELECT m.model FROM s "
        "JOIN ir_model_fields f ON f.model = s.model AND f.ttype = 'one2many' "
        "JOIN ir_model m ON m.model = f.relation AND m.state = 'manual' "
        "WHERE NOT EXISTS (SELECT 1 FROM ir_act_window a WHERE a.res_model = m.model) "
        "AND NOT EXISTS (SELECT 1 FROM ir_model_fields o WHERE o.relation = m.model "
        "AND o.model NOT IN (s.model, m.model))) "
        "SELECT model FROM s",
    )
    return {r["model"] for r in rows if _MODEL.match(r["model"])}


def _owners(cmp, db: str) -> dict[str, set[str]]:
    """Every model and the installed modules with an xml id on it. Studio and an import put
    ids on models too: those do not make it theirs."""
    rows = cmp.q(
        db,
        "SELECT m.model, x.module FROM ir_model m LEFT JOIN (SELECT d.res_id, d.module "
        "FROM ir_model_data d JOIN ir_module_module i ON i.name = d.module "
        f"WHERE d.model = 'ir.model' AND i.state = 'installed' AND i.name <> '{STUDIO}') x "
        "ON x.res_id = m.id",
    )
    owners: dict[str, set[str]] = {}
    for r in rows:
        if _MODEL.match(r["model"]):
            owners.setdefault(r["model"], set()).update({r["module"]} - {None})
    return owners


def _of(cmp, db: str, owners: dict[str, set[str]], modules: set[str]) -> tuple[set, set]:
    """The models only `modules` and what is built on them have: with an id of `modules`
    itself, and without one."""
    rows = cmp.q(
        db,
        "SELECT m.name, d.name AS needs FROM ir_module_module m "
        "JOIN ir_module_module_dependency d ON d.module_id = m.id WHERE m.state = 'installed'",
    )
    on: dict[str, set[str]] = {}
    for r in rows:
        on.setdefault(r["needs"], set()).add(r["name"])
    family, todo = set(modules), list(modules)
    while todo:
        found = on.get(todo.pop(), set()) - family
        family |= found
        todo += found
    only = {m for m, names in owners.items() if names and names <= family}
    own = {m for m in only if owners[m] & modules}
    return own, only - own


def _in(names) -> str:
    return ", ".join(f"'{n}'" for n in sorted(names)) or "''"


def went_along(cmp, model: str, gone: set[int]) -> set[int]:
    """Of `gone`, the rows that cannot be without something of Enterprise's that left."""
    return _on(cmp, "ref", model, gone)


def came_along(cmp, model: str, made: set[int]) -> set[int]:
    """Of `made`, the rows on a record in an open app, like the address of a helpdesk team."""
    return _on(cmp, "work", model, made)


def _on(cmp, db: str, model: str, found: set[int]) -> set[int]:
    if not cmp.enterprise:
        return set()
    which, modules = (GONE_WITH, cmp.enterprise) if db == "ref" else (CAME_WITH, cmp.opened())
    names = [n for n in modules if _NAME.match(n)]
    if not names or model not in which or not found:
        return set()
    if which is CAME_WITH and model in NEEDS and NEEDS[model] not in cmp.tables(db):
        return set()
    where = which[model].format(leaving=_in(names), dead=_in(cmp.one_side(db)))
    ids = ", ".join(str(int(i)) for i in sorted(found))
    table = model.replace(".", "_")
    rows = cmp.q(db, f'SELECT t.id FROM "{table}" t WHERE t.id IN ({ids}) AND ({where})')
    return {r["id"] for r in rows}
