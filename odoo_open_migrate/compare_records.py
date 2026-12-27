"""Quality check 1, when a model's count differs: is it the same records after all?

Check 1 counts the records no installed module owns. A hop can give a
customer's record an xml id of a module (19.0 does so for journals) or take
one away, and then the count differs while every record is still there. An
upgrade keeps a record's id, so the ids tell which records really went and
which are new.
"""

from . import compare_expected
from .compare_data import HOP_MAKES, KEPT_ASIDE, MADE_OF, MADE_WITH_PARENT, ON_ANY, PARENTS
from .compare_enterprise import came_along, went_along

TABLES = {"ir.actions.server": "ir_act_server"}  # not named after the model
MOST = 5000  # ids in one statement; a model with more that differ stays a difference
BUCKET = 20_000  # ids in one range that is looked into


def explain(cmp, model: str) -> str | None:
    """Why the records of `model` differ without a loss, in a few words; None when it is one.
    `Expected` when an open app is meant to make the difference (compare_expected.py)."""
    ref, work = _customer_ids(cmp, model)
    if ref == work or max(len(ref - work), len(work - ref)) > MOST:
        return None  # the counts said there is a difference: not seeing it explains nothing
    if compare_expected.renumbered(cmp, model):
        ref, work = (_all_customer_ids(cmp, db, model) for db in ("ref", "work"))
        words = compare_expected.rewritten(cmp, model, ref, work, _present)
        return compare_expected.Expected(words) if words else None
    gone = (ref - work) - _present(cmp, "work", model, ref - work)
    made = (work - ref) - _present(cmp, "ref", model, work - ref)
    became, why = compare_expected.turned(cmp, model, gone, _present)
    own, words = compare_expected.added(cmp, model, made, _present)
    gone, made, why = gone - became, made - own, why + words
    kind = compare_expected.Expected if why else str
    if gone:
        aside = _kept_aside(cmp, model, gone)
        with_parent = _went_with_parent(cmp, model, gone - aside)
        along = went_along(cmp, model, gone - aside - with_parent)
        on_gone = _on_gone(cmp, model, gone - aside - with_parent - along)
        if aside | with_parent | along | on_gone != gone:
            return None
        if on_gone:
            why.append(f"{len(on_gone)} went with the record they were on")
        if along:
            why.append(f"{len(along)} went with Enterprise")
        if aside:
            why.append(f"{len(aside)} the target has no place for, kept in {KEPT_ASIDE[model][0]}")
        if with_parent:
            why.append(f"{len(with_parent)} went with a {PARENTS[model][0]} of Odoo's own")
    if made:
        by_hop = _made_by_hop(cmp, model, made)
        with_app = came_along(cmp, model, made - by_hop)
        if by_hop | with_app == made:
            if by_hop:
                why.append(f"{len(by_hop)} made by the hop")
            if with_app:
                why.append(f"{len(with_app)} made for a record in an open app")
        elif model in MADE_WITH_PARENT and _parent_of_module(cmp, "work", model, made) == made:
            why.append(f"{len(made)} made with a {PARENTS[model][0]} of Odoo's own")
        elif model in MADE_OF and _made_of(cmp, model, made) == made:
            why.append(f"{len(made)} made of {MADE_OF[model][0]}")
        else:
            return None
    return kind(", ".join(why) or "the same records, a module's xml id came or went")


def _table(model: str) -> str:
    return TABLES.get(model, model.replace(".", "_"))


def _ids(rows: list[dict]) -> set[int]:
    return {r["id"] for r in rows}


def _in(ids: set[int]) -> str:
    return ", ".join(str(int(i)) for i in sorted(ids))


def _customer_ids(cmp, model: str) -> tuple[set[int], set[int]]:
    """The customer's ids on each side, of the ranges of ids that differ."""
    table, sides = _table(model), ("ref", "work")
    sql = (
        f"SELECT t.id / {BUCKET} AS b, CAST(bit_xor(hashtextextended('', t.id)) AS text) AS h "
        f'FROM "{table}" t WHERE {{0}} GROUP BY 1'
    )
    a, b = ({r["b"]: r["h"] for r in cmp.q(d, sql.format(cmp.customers(d, model)))} for d in sides)
    out: tuple[set[int], set[int]] = (set(), set())
    for n in sorted(n for n in a.keys() | b.keys() if a.get(n) != b.get(n)):
        for ids, db in zip(out, sides, strict=True):
            where = f"t.id >= {n * BUCKET} AND t.id < {(n + 1) * BUCKET}"
            sql = f'SELECT t.id FROM "{table}" t WHERE {where} AND {cmp.customers(db, model)}'
            ids |= _ids(cmp.q(db, sql))
    return out


def _all_customer_ids(cmp, db: str, model: str) -> set[int]:
    sql = f'SELECT t.id FROM "{_table(model)}" t WHERE {cmp.customers(db, model)} LIMIT {MOST}'
    return _ids(cmp.q(db, sql))


def _present(cmp, db: str, model: str, ids: set[int]) -> set[int]:
    if not ids:
        return set()
    table = _table(model)
    return _ids(cmp.q(db, f'SELECT t.id FROM "{table}" t WHERE t.id IN ({_in(ids)})'))


def _made_by_hop(cmp, model: str, made: set[int]) -> set[int]:
    """Of `made`, the rows of the kind the hop makes itself (`HOP_MAKES`)."""
    if model not in HOP_MAKES:
        return set()
    if HOP_MAKES[model] == "true":
        return made
    sql = f"WHERE t.id IN ({_in(made)}) AND {HOP_MAKES[model]}"
    return _ids(cmp.q("work", f'SELECT t.id FROM "{model.replace(".", "_")}" t {sql}'))


def _went_with_parent(cmp, model: str, gone: set[int]) -> set[int]:
    """Of `gone`, the lines of a record a module owned that is gone as well."""
    parents = _module_parents(cmp, "ref", model, gone)
    left = _present(cmp, "work", PARENTS[model][0], set(parents.values())) if parents else set()
    return {i for i, parent in parents.items() if parent not in left}


def _on_gone(cmp, model: str, gone: set[int]) -> set[int]:
    """Of `gone`, the messages on a record that is gone itself (`ON_ANY`)."""
    if model not in ON_ANY or not gone:
        return set()
    of, column = ON_ANY[model]
    rows = cmp.q(
        "ref",
        f'SELECT t.id, t."{of}" AS model, t."{column}" AS res FROM "{_table(model)}" t '
        f"WHERE t.id IN ({_in(gone)})",
    )
    out = set()
    for name in {r["model"] for r in rows if r["model"]}:
        on = {r["id"]: r["res"] for r in rows if r["model"] == name and r["res"]}
        if _table(name) not in cmp.tables("work"):
            continue
        left = _present(cmp, "work", name, set(on.values()))
        out |= {i for i, res in on.items() if res not in left}
    return out


def _parent_of_module(cmp, db: str, model: str, ids: set[int]) -> set[int]:
    return set(_module_parents(cmp, db, model, ids))


def _module_parents(cmp, db: str, model: str, ids: set[int]) -> dict[int, int]:
    """Of `ids`, the lines of a record a module owns, and that record."""
    if model not in PARENTS or not ids:
        return {}
    parent, column = PARENTS[model]
    table = model.replace(".", "_")
    rows = cmp.q(
        db,
        f'SELECT t.id, t."{column}" AS parent FROM "{table}" t WHERE t.id IN ({_in(ids)}) '
        f"AND EXISTS (SELECT 1 FROM ir_model_data d JOIN ir_module_module mm "
        f"ON mm.name = d.module WHERE d.model = '{parent}' AND d.res_id = t.\"{column}\")",
    )
    return {r["id"]: r["parent"] for r in rows}


def _kept_aside(cmp, model: str, gone: set[int]) -> set[int]:
    """Of `gone`, the rows a hop took out on purpose and that are in its own table."""
    if model not in KEPT_ASIDE or KEPT_ASIDE[model][0] not in cmp.tables("work"):
        return set()
    table, what = KEPT_ASIDE[model]
    return _ids(
        cmp.q("work", f'SELECT t.id FROM "{table}" t WHERE t.id IN ({_in(gone)}) AND ({what})')
    )


def _made_of(cmp, model: str, made: set[int]) -> set[int]:
    """Of `made`, the rows a hop made of something else."""
    table = model.replace(".", "_")
    what = MADE_OF[model][1]
    return _ids(
        cmp.q("work", f'SELECT t.id FROM "{table}" t WHERE t.id IN ({_in(made)}) AND ({what})')
    )
