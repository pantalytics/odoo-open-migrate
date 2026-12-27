"""Check 13's other half: the links between records, and values kept per company.

**Links.** A many2many (the taxes on a line, the tags of a contact, who may read a dashboard)
is a table of two numbers. The table and its columns come from the field's own books on each
side, so a rename is followed by itself. A link that went or came fails, unless one of its
two records did, or a module writes it on every update.

**Values per company.** Up to 17.0 they are rows of `ir_property`, from 18.0 a column on the
record with a value per company. A value set for every company at once counts for each company
that has none of its own. A value the target has as its default is not lost.
"""

from . import compare_known as known
from .compare_sql import check, few
from .compare_types import in_english, text_sql

SAME_LINK = ("ttype", "link", "a", "b")
GROUPS = "res.groups"
TAXED = {"product_taxes_rel": "customer", "product_supplier_taxes_rel": "vendor"}
BUCKET = 20_000
SMALL = 50_000  # links read at once
WINDOW = 200_000  # ids of one model whose values per company are read at a time


def links(values) -> tuple[list[str], int]:
    """What is wrong with the links, in words, and how many many2many fields were compared."""
    ref, work = values.ref, values.work
    todo, seen = {}, set()
    for model, fields in ref.fields.items():
        now = values.moves.get(model)
        if not now or model in known.STRUCTURE or model.startswith(known.STRUCTURE_PREFIXES):
            continue
        for name, f in sorted(fields.items()):
            if f["ttype"] != "many2many" or f["link"] not in ref.columns or f["link"] in seen:
                continue
            new = next(
                (
                    work.fields[now][n]
                    for n in values.column_now(model.replace(".", "_"), name)
                    if n in work.fields[now]
                ),
                None,
            ) or next(  # another name for the field, the same table
                (n for n in work.fields[now].values() if all(n[k] == f[k] for k in SAME_LINK)), None
            )
            if (
                (f["link"], "") in values.known.allow
                or model in known.OTHER_IDS
                or not f["a"]
                or not f["b"]
            ):
                continue
            seen.add(f["link"])
            if new and new["ttype"] == "many2many" and new["link"] in work.columns:
                todo[f["link"]] = (model, f, new)
            else:
                values.links_gone.append((model, f))
    sql = (
        "json_build_array(count(*), bit_xor(hashtextextended(concat(t.{a}, ',', t.{b}), 0))::text)"
        ' AS v FROM "{link}" t'
    )
    sums = [
        values.many(side, {k: sql.format(**f[n]) for k, f in todo.items()})
        for n, side in ((1, ref), (2, work))
    ]
    for model, f in values.links_gone:
        rows = values.cmp.q(ref.db, f'SELECT count(DISTINCT {f["a"]}) AS n FROM "{f["link"]}"')
        if rows[0]["n"]:
            values.lost(model, f, rows[0]["n"])
    wrong = []
    for link, (model, f, new) in todo.items():
        if sums[0][link] != sums[1][link]:
            lost, made = _pairs(values, model, f, new, [s[link][0] for s in sums])
            if made and link in values.known.made:
                rows = values.cmp.q("work", values.known.made[link])
                hop = made & {(r["a"], r["b"]) for r in rows}
                made -= hop
                if hop:
                    values.links_made[link] = {a for a, _ in hop}
            if values.opened and (own := values.opened.taxes.linked(model, f["name"])):
                lost, made = ({p for p in some if p[0] not in own} for some in (lost, made))
            what = [f"{len(x)} {w}" for x, w in ((lost, "gone"), (made, "new")) if x]
            if what:
                ids = few(sorted({a for a, _ in lost | made}), 5)
                wrong.append(f"{model} {f['name']}: {', '.join(what)} (ids {ids})")
                values.sample_links(model, f["name"], lost, made)
    values.link_ids = todo
    return wrong, len(todo)


def _pairs(values, model: str, f: dict, new: dict, sizes: list[int]) -> tuple[set, set]:
    """The links that went and that came, of records that are on both sides."""
    cmp, sides = values.cmp, ((values.ref, f), (values.work, new))
    became = values.opened.became if values.opened else {}
    if values.opened and {model, f["relation"]} & (values.opened.models - became.keys()):
        return set(), set()  # nobody wrote down which record is which
    if max(sizes) < SMALL or {model, f["relation"]} & became.keys():
        found = []
        for side, x in sides:
            sql = f'SELECT t.{x["a"]} AS a, t.{x["b"]} AS b FROM "{x["link"]}" t'
            found.append({(r["a"], r["b"]) for r in cmp.q(side.db, sql)})
        if {model, f["relation"]} & became.keys():
            return _became(values.opened, model, f["relation"], *found), set()
        lost, made = found[0] - found[1], found[1] - found[0]
    else:
        lost, made = _pairs_by_range(cmp, sides)
    ends = ((model, 0), (f["relation"], 1))
    own = _own_rights(values, model, f["relation"], lost | made)
    for name, end in ends:
        ids = {pair[end] for pair in lost | made}
        now = values.moves.get(name, name)
        gone = _gone(values, values.ref, name, ids) | _gone(values, values.work, now, ids)
        own = {p for p in own if p[end] not in gone}
        bad = gone | (
            values.shipped["ref"].get(name, set()) | values.shipped["work"].get(now, set())
        )
        bad -= values.changed_by_person.get(name, set())
        if name in known.SETUP:
            bad |= values.untouched.get(name, set())
        lost = {p for p in lost if p[end] not in bad or p in own}
        made = {p for p in made if p[end] not in bad or p in own}
    return lost, made


def _own_rights(values, model: str, to: str, pairs: set) -> set:
    """Of the links to a group, those of a record no module ships: a group is a module's, but no
    module's update writes who may use the customer's own record. Users: check 6."""
    if GROUPS not in (model, to) or "res.users" in (model, to) or model == to:
        return set()
    other, end = (to, 1) if model == GROUPS else (model, 0)
    shipped = values.owned.get(other, set())
    return {p for p in pairs if p[end] not in shipped}


def _became(opened, model: str, to: str, old: set, new: set) -> set:
    """The links of an Enterprise model that are not on what its records became."""

    def now(name: str, i: int):
        if name not in opened.became:
            return i
        return (opened.now(name, i) or (None, None))[1]

    return {(a, b) for a, b in old if (now(model, a), now(to, b)) not in new}


def _pairs_by_range(cmp, sides) -> tuple[set, set]:
    """The same for a table too big to read whole: only the ranges that differ."""
    hashed = []
    for side, x in sides:
        rows = cmp.q(
            side.db,
            f"SELECT t.{x['a']} / {BUCKET} AS k, count(*) || '/' || "
            f"bit_xor(hashtextextended(concat(t.{x['a']}, ',', t.{x['b']}), 0)) AS h "
            f'FROM "{x["link"]}" t GROUP BY 1',
        )
        hashed.append({r["k"]: r["h"] for r in rows})
    lost, made = set(), set()
    for k in hashed[0].keys() | hashed[1].keys():
        if k is None or hashed[0].get(k) == hashed[1].get(k):
            continue
        found = []
        for side, x in sides:
            rows = cmp.q(
                side.db,
                f'SELECT t.{x["a"]} AS a, t.{x["b"]} AS b FROM "{x["link"]}" t '
                f"WHERE t.{x['a']} >= {k * BUCKET} AND t.{x['a']} < {(k + 1) * BUCKET}",
            )
            found.append({(r["a"], r["b"]) for r in rows})
        lost |= found[0] - found[1]
        made |= found[1] - found[0]
    return lost, made


def _gone(values, side, model: str, ids: set[int]) -> set[int]:
    table = side.table_of(model) if ids else None
    if not table:
        return set()
    ids, left = sorted(i for i in ids if i), set()
    for n in range(0, len(ids), 5000):
        some = ", ".join(map(str, ids[n : n + 5000]))
        rows = values.cmp.q(side.db, f'SELECT id FROM "{table}" WHERE id IN ({some})')
        left |= {r["id"] for r in rows}
    return set(ids) - left


def per_company(values) -> tuple[list[str], int]:
    """The values that were in `ir_property` against the columns 18.0 made of them."""
    if "ir_property" not in values.ref.columns or "ir.property" in values.work.models:
        return [], 0
    cmp, wrong = values.cmp, []
    companies = [r["id"] for r in cmp.q("ref", "SELECT id FROM res_company")]
    fields = cmp.q(
        "ref",
        "SELECT f.model, f.name, p.type, max(split_part(p.res_id, ',', 2)::int) AS top "
        "FROM ir_property p JOIN ir_model_fields f ON f.id = p.fields_id "
        "WHERE p.res_id IS NOT NULL GROUP BY 1, 2, 3 ORDER BY 1, 2, 3",
    )
    for f in fields:
        now = values.moves.get(f["model"])
        table = values.work.table_of(now) if now else None
        if not table:
            continue
        old_name = f["model"].replace(".", "_")
        places = [
            c
            for c in values.column_now(old_name, f["name"])
            if values.work.columns[table].get(c) == "jsonb" and c in values.work.fields[now]
        ]
        if not places:
            values.lost_fields.append(
                {"model": f["model"], "field": f["name"], "label": f["name"], "own": False,
                 "records": _count(cmp, f)}
            )  # fmt: skip
            continue
        ids: set[int] = set()
        for low in range(0, f["top"] + 1, WINDOW):
            ids |= _company_values(values, f, table, places[0], low, companies)
        ids -= _gone(values, values.work, now, ids)
        if ids:
            wrong.append(f"{f['model']} {f['name']} on {len(ids)} (ids {few(sorted(ids), 5)})")
    return wrong, len(fields)


def _count(cmp, f: dict) -> int:
    sql = (
        "SELECT count(DISTINCT p.res_id) AS n FROM ir_property p JOIN ir_model_fields f "
        f"ON f.id = p.fields_id WHERE f.model = '{f['model']}' AND f.name = '{f['name']}' "
        "AND p.res_id IS NOT NULL"
    )
    return cmp.q("ref", sql)[0]["n"]


# The value of a row of ir_property, as the text its column has per company.
_VALUE = {
    "many2one": "coalesce(split_part(t.value_reference, ',', 2), '')",
    "float": "value_float",
    "integer": "value_integer",
    "boolean": "CASE WHEN t.value_integer <> 0 THEN 'true' ELSE '' END",
    "date": "coalesce(t.value_datetime::date::text, '')",
    "datetime": "coalesce(t.value_datetime::text, '')",
}


def _company_values(values, f, table, column, low, companies) -> set[int]:
    """The ids from `low` whose value differs for a company."""
    cmp, kind = values.cmp, _VALUE.get(f["type"], "coalesce(t.value_text, '')")
    if kind.startswith("value_"):
        kind = text_sql(kind, "float8" if kind == "value_float" else "int4", "", {})
    old: dict[int, dict] = {}
    for r in cmp.q(
        "ref",
        f"SELECT split_part(t.res_id, ',', 2)::int AS id, t.company_id AS c, {kind} AS v "
        "FROM ir_property t JOIN ir_model_fields f ON f.id = t.fields_id "
        f"WHERE f.model = '{f['model']}' AND f.name = '{f['name']}' AND t.res_id IS NOT NULL "
        f"AND split_part(t.res_id, ',', 2)::int BETWEEN {low} AND {low + WINDOW - 1}",
    ):
        old.setdefault(r["id"], {})[r["c"]] = r["v"]
    if not old:
        return set()
    new: dict[int, dict] = {}
    for r in cmp.q(
        "work",
        f'SELECT t.id, v.key AS c, v.value AS v FROM "{table}" t, '
        f'jsonb_each_text(t."{column}") v WHERE t."{column}" IS NOT NULL '
        f"AND t.id BETWEEN {low} AND {low + WINDOW - 1}",
    ):
        new.setdefault(r["id"], {})[int(r["c"])] = r["v"] or ""  # null: empty on purpose
    default = {
        r["c"]: r["v"]
        for r in cmp.q(
            "work",
            "SELECT d.company_id AS c, d.json_value AS v FROM ir_default d JOIN ir_model_fields f "
            f"ON f.id = d.field_id WHERE f.model = '{f['model']}' AND f.name = '{column}' "
            "AND d.user_id IS NULL AND d.condition IS NULL",
        )
    }
    out = set()
    for i, by_company in old.items():
        for c in companies:
            value = by_company.get(c, by_company.get(None))
            if value is None:
                continue
            now = new.get(i, {}).get(c)
            if now is None:
                now = str(default.get(c, default.get(None)) or "").strip('"')
            if not _equal(value, now):
                out.add(i)
    return out


def _equal(a: str, b: str) -> bool:
    a, b = ("" if x in ("false", "0", "0.0", "null") else x for x in (a, b))
    if a == b:
        return True
    try:
        return abs(float(a or 0) - float(b or 0)) < 1e-6
    except ValueError:
        return False


def counters(values) -> list[str]:
    """PostgreSQL's own counters: the next number of a series, and the next id of a table.
    One that went back gives a number that is in use already."""
    cmp, wrong = values.cmp, []
    if "ir_sequence" in values.ref.columns and "ir_sequence" in values.work.columns:
        sql = (
            "SELECT s.id, coalesce(q.last_value, 0) AS n FROM ir_sequence s JOIN pg_sequences q "
            "ON q.schemaname = 'public' AND q.sequencename = "
            "'ir_sequence_' || lpad(s.id::text, greatest(3, length(s.id::text)), '0') "
            "WHERE s.implementation = 'standard'"
        )
        a, b = ({r["id"]: r["n"] for r in cmp.q(db, sql)} for db in ("ref", "work"))
        back = sorted(i for i in a.keys() & b.keys() if b[i] < a[i])
        if back:
            wrong.append(f"the next number of a series went back (ids {few(back, 5)})")
    last = {
        r["s"]: r["n"]
        for r in cmp.q(
            "work",
            "SELECT sequencename AS s, coalesce(last_value, 0) AS n FROM pg_sequences "
            "WHERE schemaname = 'public'",
        )
    }
    tables = [t for t in values.work.columns if f"{t}_id_seq" in last]
    tops = values.many(
        values.work, {t: f'to_json(coalesce(max(t.id), 0)) AS v FROM "{t}" t' for t in tables}
    )
    behind = sorted(t for t in tables if tops[t] > last[f"{t}_id_seq"])
    if behind:
        wrong.append(f"new records would get an id that is in use: {few(behind, 5)}")
    return wrong


SHOWN = 12


def every_value(cmp, values) -> dict:
    """Check 13 (compare_values.py says how), with what it found in words."""
    values.run()
    wrong_links, n_links = links(values)
    wrong_company, n_company = per_company(values)
    cmp.gone_fields = values.not_there()
    lost = [d for d in values.differences if not d.shipped]
    overwritten = [d for d in values.differences if d.shipped]
    exported = values.opened.fields if values.opened else set()
    own = [f for f in values.lost_fields if f["own"] and (f["model"], f["field"]) not in exported]
    bad = [d.say(f"{d.table.replace('_', '.')} {d.column}") for d in lost]
    bad += wrong_links + wrong_company + counters(values)
    bad += [f"your own field {f['field']} of {f['model']} is gone" for f in own]
    bad += values.went_wrong
    tables, columns = values.compared
    detail = (
        f"{columns} fields of {tables} models, {n_links} kinds of links and {n_company} values "
        "per company compared, record by record"
    )
    if bad:
        detail += f"; {len(bad)} differ: {'; '.join(bad[:SHOWN])}"
        detail += f"; and {len(bad) - SHOWN} more" if len(bad) > SHOWN else ""
    if values.opened and values.opened.not_compared:
        detail += "; in an open app with numbers of its own, not compared one by one: "
        detail += few(sorted(values.opened.not_compared), 8)
    if overwritten:
        said = few([d.say(f"{d.table} {d.column}") for d in overwritten], 5)
        detail += f"; changes to standard records written over: {said}"
    return {**check(13, "Every value", not bad, detail), "attention": attention(values)}


def two_numbers(values) -> list[dict]:
    """19.0 has no mobile field: who has their phone and mobile together in the one it has."""
    items = []
    for table, what, where in (
        ("res_partner", "contacts", "Contacts"),
        ("crm_lead", "leads and opportunities", "CRM"),
    ):
        columns = values.work.columns.get(table, {})
        if "openupgrade_legacy_19_0_phone" not in columns or "mobile" not in columns:
            continue
        sql = (
            f"SELECT count(*) AS n FROM {table} t WHERE t.mobile <> '' "
            "AND t.phone = t.openupgrade_legacy_19_0_phone || ' // ' || t.mobile"
        )
        n = sum(r["n"] for r in values.cmp.q("work", sql))
        if n:
            detail = 'The new version has one phone field, with both in it: "phone // mobile".'
            items.append(
                {"what": f"{n} {what} with a phone and a mobile number", "stops": False,
                 "where": f"{where}, search for // in the phone number", "detail": detail
                 + " Calling or texting such a number does not work until one of them is out."}
            )  # fmt: skip
    if "partner_mobile" in values.ref.columns.get("hr_applicant", {}):
        sql = (
            "SELECT count(*) AS n FROM hr_applicant t WHERE t.partner_phone <> '' "
            "AND t.partner_mobile <> '' AND t.partner_phone <> t.partner_mobile"
        )
        if n := values.cmp.q("ref", sql)[0]["n"]:
            items.append(
                {"what": f"{n} applicants with a phone and a mobile number", "stops": False,
                 "where": "Recruitment, Applications",
                 "detail": "An application has one number now: the mobile one. The phone number is "
                 "still on the contact, when the applicant has one."}
            )  # fmt: skip
    return items


def _by_the_hop(values) -> list[dict]:
    """What Odoo itself changed on records of the customer's, and a person may want otherwise."""
    items = []
    for link, ids in values.links_made.items():
        if link not in TAXED:
            continue
        which = TAXED[link]
        items.append(
            {"what": f"{len(ids)} products got a {which} tax of another company",
             "where": "Sales, Products", "stops": False,
             "detail": "They had a tax in one of your companies and none in the other. Odoo gave "
             f"them the usual tax of that other company (ids {few(sorted(ids), 5)})."}
        )  # fmt: skip
    for (table, _column), names in values.renamed.items():
        some = [f'"{in_english(old)}" is "{in_english(new)}"' for old, new in names]
        items.append(
            {"what": f"{len(names)} names from the chart of accounts were changed",
             "where": f"Accounting, Configuration ({table.replace('_', '.')})", "stops": False,
             "detail": f"Odoo wrote its own names again: {few(some, 6)}."}
        )  # fmt: skip
    return items


def attention(values) -> list[dict]:
    """What did not get lost by a mistake, but is not in the new version either."""
    items = two_numbers(values)
    if values.opened:
        items += values.opened.attention()
    by_model: dict[str, list[dict]] = {}
    for f in values.lost_fields:
        if f["own"] or (f["model"], f["field"]) in known.CARRIED:
            continue
        if values.opened and values.opened.theirs(f):
            continue
        if f["field"] not in known.CARRIED_NAMES and not f["model"].startswith(known.PROGRAM):
            by_model.setdefault(f["model"], []).append(f)
    if by_model:
        said = []
        for model, fields in sorted(by_model.items()):
            some = [f"{f['label']} ({f['field']}, on {f['records']})" for f in fields]
            said.append(f"{model}: {few(some, 6)}")
        items.append(
            {"what": f"{sum(map(len, by_model.values()))} fields that had a value",
             "where": "nowhere: the new version of Odoo does not have them", "stops": False,
             "detail": f"{'; '.join(said)}."}
        )  # fmt: skip
    items += _by_the_hop(values)
    if values.went:
        said = [
            f"{n} of {model}{f' ({names})' if names else ''}" for model, names, n in values.went
        ]
        items.append(
            {"what": f"{sum(n for *_, n in values.went)} demo and standard records",
             "where": "nowhere: their app does not ship them any more, or is gone itself",
             "stops": False,
             "detail": f"Odoo itself was the last to write on them: {'; '.join(said)}."}
        )  # fmt: skip
    return items
