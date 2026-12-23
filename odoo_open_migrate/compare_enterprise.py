"""Check 1 after Enterprise went: rows no module owned that went because what they stand on
is Enterprise's, or that came with a record in an open app. Measured on a filled Enterprise
19.0 (docs/spikes/enterprise_to_community.md).
"""

import re

_NAME = re.compile(r"^[a-z0-9_]+$")

_LEAVES = (
    "SELECT 1 FROM ir_model_data d WHERE d.module IN ({{leaving}}) "
    "AND d.model = '{model}' AND d.res_id = {id}"
)
_ON_DEAD_MESSAGE = (
    "EXISTS (SELECT 1 FROM mail_message m WHERE m.id = t.mail_message_id AND m.model IN ({dead}))"
)
# SQL on the row `t` in `ref`: the payment method, the model an alias makes records of, the
# screen a button is on, the chatter a mail was sent for, the page a website's menu opens.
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
    return ", ".join(f"'{n}'" for n in sorted(names)) or "''"


def went_along(cmp, model: str, gone: set[int]) -> set[int]:
    """Of `gone`, the rows that cannot be without something of Enterprise's that left."""
    return _on(cmp, "ref", model, gone)


def came_along(cmp, model: str, made: set[int]) -> set[int]:
    """Of `made`, the rows on a record in an open app, like the address of a helpdesk team."""
    return _on(cmp, "work", model, made)


def _on(cmp, db: str, model: str, found: set[int]) -> set[int]:
    names = [n for n in cmp.enterprise if _NAME.match(n)]
    if not names or model not in GONE_WITH or not found:
        return set()
    where = GONE_WITH[model].format(leaving=_in(names), dead=_in(cmp.one_side(db)))
    ids = ", ".join(str(int(i)) for i in sorted(found))
    table = model.replace(".", "_")
    rows = cmp.q(db, f'SELECT t.id FROM "{table}" t WHERE t.id IN ({ids}) AND ({where})')
    return {r["id"] for r in rows}
