"""Quality check 1, when a model's count differs: is it the same records after all?

Check 1 counts the records no installed module owns. A hop can give a
customer's record an xml id of a module (19.0 does so for journals) or take
one away, and then the count differs while every record is still there. An
upgrade keeps a record's id, so the ids tell which records really went and
which are new.
"""

from .compare_data import HOP_MAKES, PARENTS

MOST = 5000  # ids in one statement; a model with more of them stays a difference


def explain(cmp, model: str, before: int, after: int) -> str | None:
    """Why `before` to `after` is no loss, in a few words, or None when it is one."""
    if max(before, after) > MOST:
        return None
    ref, work = _customer_ids(cmp, "ref", model), _customer_ids(cmp, "work", model)
    if len(ref) != before or len(work) != after:
        return None
    gone = (ref - work) - _present(cmp, "work", model, ref - work)
    made = (work - ref) - _present(cmp, "ref", model, work - ref)
    why = []
    if gone:
        with_parent = _went_with_parent(cmp, model, gone)
        if with_parent != gone:
            return None
        why.append(f"{len(gone)} went with a {PARENTS[model][0]} of Odoo's own")
    if made:
        if model not in HOP_MAKES or _made_by_hop(cmp, model, made) != made:
            return None
        why.append(f"{len(made)} made by the hop")
    return ", ".join(why) or "the same records, a module's xml id came or went"


def _ids(rows: list[dict]) -> set[int]:
    return {r["id"] for r in rows}


def _in(ids: set[int]) -> str:
    return ", ".join(str(int(i)) for i in sorted(ids))


def _customer_ids(cmp, db: str, model: str) -> set[int]:
    table = model.replace(".", "_")
    return _ids(cmp.q(db, f'SELECT t.id FROM "{table}" t WHERE {cmp.customers(db, model)}'))


def _present(cmp, db: str, model: str, ids: set[int]) -> set[int]:
    if not ids:
        return set()
    table = model.replace(".", "_")
    return _ids(cmp.q(db, f'SELECT t.id FROM "{table}" t WHERE t.id IN ({_in(ids)})'))


def _made_by_hop(cmp, model: str, made: set[int]) -> set[int]:
    """Of `made`, the rows of the kind the hop makes itself (`HOP_MAKES`)."""
    if HOP_MAKES[model] == "true":
        return made
    sql = f"WHERE t.id IN ({_in(made)}) AND {HOP_MAKES[model]}"
    return _ids(cmp.q("work", f'SELECT t.id FROM "{model.replace(".", "_")}" t {sql}'))


def _went_with_parent(cmp, model: str, gone: set[int]) -> set[int]:
    """Of `gone`, the lines of a record a module owned that is gone as well."""
    if model not in PARENTS:
        return set()
    parent, column = PARENTS[model]
    table = model.replace(".", "_")
    rows = cmp.q(
        "ref",
        f'SELECT t.id, t."{column}" AS parent FROM "{table}" t WHERE t.id IN ({_in(gone)}) '
        f"AND EXISTS (SELECT 1 FROM ir_model_data d JOIN ir_module_module mm "
        f"ON mm.name = d.module WHERE d.model = '{parent}' AND d.res_id = t.\"{column}\")",
    )
    left = _present(cmp, "work", parent, {r["parent"] for r in rows})
    return {r["id"] for r in rows if r["parent"] not in left}
