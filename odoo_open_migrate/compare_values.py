"""Quality check 13: every stored value of every record, `ref` against `work`.

Not a list of columns to look at: every column of every table with records that both sides
have, the customer's own fields and tables (`x_`, apps not from Odoo) and the links between
records (many2many) included, minus a short list of known differences per hop
(compare_known.py), each measured and written down with its reason.

**How.** One statement per side gives, per column, one 64 bit number over the whole table:
`bit_xor(hashtextextended(value, id))`. Equal numbers: equal values on every record. Only for a
column that differs the table is read again per `BUCKET` ids, and only of the ranges that
differ the values themselves, which are compared here, record by record. A million rows cost
seconds, and what differs is known by id.

**The same value** in two databases need not be the same text (`same`): empty, false, zero and
nothing are one; a number is compared to 6 decimals; a text that became one per language or
per company holds the old text; a model's name goes by its new name.

**Which records.** Those on both sides (what went or came is check 1's). A record a module
ships and may write again on every update (its xml id is not `noupdate`) is the module's: it is
left out, unless a person changed it in the source (`write_uid` is not Odoo's own user); then
the change that got lost is named without failing the check.

**Where a value went** when the hop renames: compare.MOVES for tables, data/renames.json for
columns, the field's own books for many2many tables. A field the target does not have is named
with how many records had a value in it; one of the customer's own fails the check.
"""

import json
from pathlib import Path

from . import compare_known as known
from .compare_data import MOVES, PARTIAL
from .compare_look import (
    BUCKET,
    COLUMNS_AT_A_TIME,
    MAX_RANGES,
    Difference,
    Look,
    Table,
    ranges,
    windows,
    without,
)
from .compare_opened import Opened
from .compare_sql import few
from .compare_types import Side, text_sql
from .runner import RunError

LABELS = ("complete_name", "name", "title", "login")  # what a record is called, the first it has
RENAMES = json.loads((Path(__file__).parent / "data" / "renames.json").read_text())
NAMED = 25  # records that went with an app, shown by name
MAX_ANSWER = 8_000_000  # bytes that one statement is expected to answer
MAX_SQL = 90_000  # characters in one statement: it is one argument of a command


def _named(model: str) -> str:
    """SQL: the row `t` has an xml id, a product also through its variant."""
    named = "EXISTS (SELECT 1 FROM ir_model_data d WHERE d.model = '{}' AND d.res_id = {})"
    if model != "product.template":
        return named.format(model, "t.id")
    variant = named.format("product.product", "p.id")
    return (
        f"({named.format(model, 't.id')} OR EXISTS (SELECT 1 FROM product_product p "
        f"WHERE p.product_tmpl_id = t.id AND {variant}))"
    )


class Values(Look):
    def __init__(self, cmp, hops: list[str]):
        self.cmp, self.hops = cmp, hops
        self.known = known.for_hops(hops)
        self.ref, self.work = Side(cmp, "ref"), Side(cmp, "work")
        self.moves = self._moves()
        self.opened = Opened(cmp, self) if cmp.enterprise else None
        self.lost_fields: list[dict] = []  # what the report names: fields the target has not
        self.differences: list[Difference] = []
        self.went: list[tuple[str, str, int]] = []  # model, names, how many: shipped, gone
        self.went_wrong: list[str] = []  # the same, but a person had changed them
        self.went_ids: dict[str, set[int]] = {}  # model to the shipped ids that went
        self.links_made: dict[str, set[int]] = {}  # many2many table to the ids Odoo added one to
        self.renamed: dict[tuple[str, str], list] = {}  # names of the chart of accounts
        self.template_of: dict[int, int] = {}  # of the products an app brought
        self._again: dict[str, dict[int, set[str]]] | None = None
        self.links_gone: list[tuple] = []
        self.shipped: dict[str, dict[str, set[int]]] = {}
        self.changed_by_person: dict[str, set[int]] = {}  # model to shipped ids
        self.untouched: dict[str, set[int]] = {}  # the same, nobody changed them

    # -- where things are now ----------------------------------------------------

    def _moves(self) -> dict[str, str]:
        out = {}
        for old in self.ref.models:
            new = old
            for _ in range(3):
                if new not in self.work.models and new in MOVES:
                    new = MOVES[new]
            if new in self.work.models:
                out[old] = new
        return out

    def column_now(self, table: str, column: str) -> list[str]:
        """The names a column may have in the target, the renamed one first."""
        names = [column]
        for hop in self.hops:
            renames = RENAMES.get(hop, {}).get("columns", {})
            for t in {table, MOVES.get(table.replace("_", "."), table).replace(".", "_")}:
                names = [*(renames[t][n] for n in names if n in renames.get(t, {})), *names]
        return list(dict.fromkeys(names))

    def tables(self) -> list[Table]:
        out = []
        for model, now in sorted(self.moves.items()):
            if model in known.STRUCTURE or model.startswith(known.STRUCTURE_PREFIXES):
                continue
            if model != now and model in PARTIAL:
                continue  # with ids of their own; check 4 has what they are worth
            name, new = self.ref.table_of(model), self.work.table_of(now)
            if not name or not new or "id" not in self.ref.columns[name]:
                continue
            t = Table(name, new, model, f'"{new}"')
            if model != now and model in known.OTHER_IDS:
                was = known.OTHER_IDS[model]
                if was not in self.work.columns[new]:
                    continue
                columns = ", ".join(f'"{c}"' for c in self.work.columns[new] if c != "id")
                t.source = (
                    f'(SELECT DISTINCT ON ("{was}") "{was}" AS id, {columns} FROM "{new}" '
                    f'WHERE "{was}" IS NOT NULL ORDER BY "{was}", "{new}".id)'
                )
            if self.opened and model in self.opened.models:
                t.source = self.opened.rows(model, now, new, self.work.columns[new])
                if not t.source:
                    continue
            if self.opened:
                self.opened.rules(name, model, self.ref.columns[name])
            for column in self.ref.columns[name]:
                if column in known.NOT_VALUES or column not in self.ref.fields[model]:
                    continue
                if self.known.allow.get((name, column)) is known.ANY:
                    continue
                if t.source[0] == "(" and column in ("create_date", "create_uid"):
                    continue  # made anew by the hop, on another day
                if (name, column) in self.known.dropped:
                    t.gone.append(column)
                    continue
                places = [
                    c
                    for c in self.column_now(name, column)
                    if c in self.work.columns[new] and c in self.work.fields[now]
                ]
                if places:
                    t.pairs[column] = places
                elif self.ref.fields[model][column]["stored"]:
                    t.gone.append(column)
            out.append(t)
        return out

    # -- the numbers per column --------------------------------------------------

    def _expr(self, side: Side, t: Table, column: str, place: str | None = None) -> str:
        if side is self.ref:
            special = self.known.sql.get((t.name, column))
            if special and special[0]:
                return special[0]
            new = self.work.columns.get(t.now, {}).get(place or "", "")
            return text_sql(column, self.ref.columns[t.name][column], new, self.moves)
        special = self.known.sql.get((t.name, column))
        if special and special[1]:
            return special[1]
        old = self.ref.columns[t.name][column]
        return text_sql(place, self.work.columns[t.now][place], old, {})

    def many(self, side: Side, selects: dict, sizes: dict | None = None) -> dict:
        """Run many one-row selects of a json value in as few statements as they fit in. A value
        too big for one answer is None; `sizes` is what each is expected to answer, in bytes."""
        out, batch, size, answer = {}, {}, 0, 0
        for key, sql in selects.items():
            part, says = f"SELECT '{key}' AS k, {sql}", (sizes or {}).get(key, 0)
            if batch and (size + len(part) > MAX_SQL or answer + says > MAX_ANSWER):
                out |= self._ask(side, batch)
                batch, size, answer = {}, 0, 0
            batch[key] = part
            size += len(part) + 11
            answer += says
        return out | (self._ask(side, batch) if batch else {})

    def _ask(self, side: Side, batch: dict[str, str]) -> dict:
        try:
            rows = self.cmp.q(side.db, " UNION ALL ".join(batch.values()))
        except RunError as exc:
            if exc.reason != "query_too_big":
                raise
            if len(batch) == 1:
                return dict.fromkeys(batch)
            keys = list(batch)
            half = len(keys) // 2
            return self._ask(side, {k: batch[k] for k in keys[:half]}) | self._ask(
                side, {k: batch[k] for k in keys[half:]}
            )
        return {r["k"]: r["v"] for r in rows}

    def _presence(self, tables: list[Table]) -> list[Table]:
        """The tables with records, with the ids to leave out in `skip`."""
        some = self.many(
            self.ref,
            {t.name: f'to_json(EXISTS (SELECT 1 FROM "{t.name}")) AS v' for t in tables},
        )
        tables = [t for t in tables if some.get(t.name)]
        self.owned = self.ref.owned()
        if products := self.owned.get("product.product"):  # its template has no name of its own
            rows = self.cmp.q("ref", "SELECT id, product_tmpl_id AS t FROM product_product")
            self.template_of = {r["id"]: r["t"] for r in rows if r["id"] in products}
            self.owned.setdefault("product.template", set()).update(self.template_of.values())
        shipped = self.shipped = {s.db: s.shipped() for s in (self.ref, self.work)}
        for of in shipped.values():
            templates = {self.template_of.get(i) for i in of.get("product.product", ())} - {None}
            of.setdefault("product.template", set()).update(templates)
        for t in tables:
            now = self.moves[t.model]
            t.skip |= shipped["ref"].get(t.model, set()) | shipped["work"].get(now, set())
        self._person(tables)
        for t in tables:
            if sql := self.known.leave_out.get(t.name):
                rows = self.cmp.q("ref", f'SELECT t.id FROM "{t.name}" t WHERE {sql}')
                t.skip |= {r["id"] for r in rows}
        if seen := self.cmp.seen_before():  # adjusted when the checks ran on this result before
            views = {v["id"] for v in seen["views"]}
            for t in tables:
                t.skip |= views if t.name == "ir_ui_view" else set()
        self._not_on_both(tables)
        for t in tables:
            if went := t.only_ref & self.owned.get(t.model, set()):
                self.went_ids[t.model] = went
        return tables

    def _person(self, tables: list[Table]) -> None:
        """Which of the modules' records a person changed: always compared, and named apart when
        an update may write over them."""
        with_uid = [
            t for t in tables if self.owned.get(t.model) and "write_uid" in self.ref.columns[t.name]
        ]
        found = self.many(
            self.ref,
            {
                t.name: "coalesce(json_agg(t.id), '[]') AS v FROM (SELECT t.id FROM "
                f'"{t.name}" t WHERE t.write_uid > 1 AND {_named(t.model)}) t'
                for t in with_uid
            },
        )
        for t in tables:
            owned = self.owned.get(t.model, set())
            person = owned & set(found.get(t.name) or [])
            t.untouched = owned - person
            self.untouched[t.model] = t.untouched
            t.changed_by_person = self.changed_by_person[t.model] = t.skip & person
            t.skip -= person

    def _not_on_both(self, tables: list[Table]) -> None:
        sql = (
            "json_build_array(count(*), bit_xor(hashtextextended('', t.id)), max(t.id)) AS v "
            "FROM {0} t WHERE t.id <= {1}"
        )
        a = self.many(self.ref, {t.name: sql.format(t.rows(0), 2**31) for t in tables})
        # A new record has a higher id than any the source had, so most are out at once.
        b = self.many(self.work, {t.name: sql.format(t.rows(1), a[t.name][2]) for t in tables})
        for t in tables:
            t.count, t.top = a[t.name][0], a[t.name][2]
        differ = [t for t in tables if a[t.name][:2] != b[t.name][:2]]
        small = [t for t in differ if t.top < BUCKET]
        sql = "coalesce(json_agg(t.id), '[]') AS v FROM {0} t WHERE t.id <= {1}"
        ids = [
            self.many(side, {t.name: sql.format(t.rows(n), t.top) for t in small})
            for n, side in enumerate((self.ref, self.work))
        ]
        for t in differ:
            old, new = (set(i[t.name]) for i in ids) if t.top < BUCKET else self._differ_ids(t)
            t.only_ref = old - new
            t.skip |= old ^ new

    def _differ_ids(self, t: Table) -> list[set[int]]:
        """The ids of each side in the ranges where the two are not the same."""
        sides, ids = [], [set(), set()]
        for n, side in enumerate((self.ref, self.work)):
            sql = (
                f"SELECT t.id / {BUCKET} AS b, bit_xor(hashtextextended('', t.id))::text AS h "
                f"FROM {t.rows(n)} t WHERE t.id <= {t.top} GROUP BY 1"
            )
            sides.append({r["b"]: r["h"] for r in self.cmp.q(side.db, sql)})
        for b in sorted(sides[0].keys() | sides[1].keys()):
            if sides[0].get(b) == sides[1].get(b):
                continue
            for n, side in enumerate((self.ref, self.work)):
                sql = (
                    f"SELECT t.id FROM {t.rows(n)} t WHERE t.id >= {b * BUCKET} "
                    f"AND t.id < {(b + 1) * BUCKET} AND t.id <= {t.top}"
                )
                ids[n] |= {r["id"] for r in self.cmp.q(side.db, sql)}
        return ids

    def _where(self, t: Table, window) -> str:
        return f"t.id <= {t.top} AND {without(t.skip, *window)}"

    def _hashes(self, tables: list[Table]) -> dict[str, list]:
        """(table, column) to its places that differ, `[]` where one is equal."""
        jobs = {}
        for t in tables:
            columns = [(c, p) for c, places in t.pairs.items() for p in places]
            for w, window in enumerate(windows(t.skip)):
                for i in range(0, max(len(columns), 1), 40):
                    jobs[f"{t.name}/{w}/{i}"] = (t, window, columns[i : i + 40])
        numbers = []
        for side in (self.ref, self.work):
            selects = {}
            for key, (t, window, columns) in jobs.items():
                rows = t.rows(0 if side is self.ref else 1)
                xors = ", ".join(
                    f"bit_xor(hashtextextended({self._expr(side, t, c, p)}, t.id))::text"
                    for c, p in columns
                )
                selects[key] = (
                    f"json_build_array({xors}) AS v FROM {rows} t WHERE {self._where(t, window)}"
                )
            numbers.append(self.many(side, selects))
        differ: dict[tuple, set] = {}
        for key, (t, _window, columns) in jobs.items():
            for n, (c, p) in enumerate(columns):
                spot = differ.setdefault((t.name, c), set())
                if numbers[0][key][n] != numbers[1][key][n]:
                    spot.add(p)
        return {
            (t.name, c): [p for p in places if p in differ[(t.name, c)]]
            for t in tables
            for c, places in t.pairs.items()
            if all(p in differ[(t.name, c)] for p in places)
        }

    # -- the whole of it ---------------------------------------------------------

    def sample(self, t, column, i, old, new) -> None:
        """A hook for the person who measures a hop: never in a report, it is their data."""

    def sample_links(self, model, name, lost, made) -> None:
        """The same, for links."""

    def run(self) -> None:
        tables = self._presence(self.tables())
        by_table: dict[str, dict[str, list[str]]] = {}
        for (name, column), places in self._hashes(tables).items():
            by_table.setdefault(name, {})[column] = places
        spots = {
            t.name: [(c, p) for c, places in by_table.get(t.name, {}).items() for p in places]
            for t in tables
        }
        small = [(t, spots[t.name]) for t in tables if t.top < BUCKET and spots[t.name]]
        found = {t.name: f for (t, _), f in zip(small, self._look_small(small), strict=True)}
        for t in tables:
            here = found.setdefault(t.name, {})
            for n in range(0, len(spots[t.name]) if t.top >= BUCKET else 0, COLUMNS_AT_A_TIME):
                here |= self._look(t, spots[t.name][n : n + COLUMNS_AT_A_TIME])
            for column, places in by_table.get(t.name, {}).items():
                self._judge(t, [here[(column, p)] for p in places if (column, p) in here])
        self._gone_fields(tables)
        self._went(tables)
        self.compared = (len(tables), sum(len(t.pairs) for t in tables))
        self.all_tables = tables

    def _judge(self, t: Table, found: list[Difference]) -> None:
        """Keep a column's difference; a column that may be in two places is where it fits best."""
        if not found or not all(d.ids for d in found):
            return
        best = min(found, key=lambda d: len(d.ids))
        others = [i for i in best.ids if i not in t.changed_by_person]
        # A module's record a person had changed and the module wrote over is named; that is what
        # an update does. Any other difference is one nobody can explain.
        best.shipped = not others
        best.ids = others or best.ids
        self.differences.append(best)

    def not_there(self) -> dict[str, list[str]]:
        """Model (its new name) to the fields the source had and the target has not; a model
        the target has not at all, with no field."""
        out: dict[str, list[str]] = {m: [] for m in self.ref.fields if m not in self.work.fields}
        for old, new in self.moves.items():
            names = sorted(self.ref.fields[old].keys() - self.work.fields[new].keys())
            if names:
                out[new] = names
        return out

    def _went(self, tables: list[Table]) -> None:
        """Records an app shipped that are gone: named, and wrong when a person changed one."""
        for t in tables:
            went = self.went_ids.get(t.model)
            if not went or t.model.startswith(known.PROGRAM):
                continue
            if changed := went & t.changed_by_person:
                self.went_wrong.append(
                    f"{len(changed)} {t.model} you had changed are gone: ids {few(changed)}"
                )
            went = went - changed
            if not went:
                continue
            columns = self.ref.columns[t.name]
            label = next((c for c in LABELS if c in columns), None)
            if label is None:
                self.went.append((t.model, "", len(went)))
                continue
            some = ", ".join(map(str, sorted(went)[:NAMED]))
            rows = self.cmp.q(
                "ref",
                f'SELECT coalesce(to_jsonb(t."{label}") ->> \'en_US\', t."{label}"::text) AS v '
                f'FROM "{t.name}" t WHERE t.id IN ({some}) ORDER BY t.id',
            )
            names = ", ".join(str(r["v"]) for r in rows)
            more = f" and {len(went) - NAMED} more" if len(went) > NAMED else ""
            self.went.append((t.model, names + more, len(went)))

    def _gone_fields(self, tables: list[Table]) -> None:
        """Fields the target does not have, with how many of the records had a value in it. One
        with the same value on every record is a default nobody chose, and is not named."""
        selects = {}
        for t in tables:
            skip = t.skip | (t.untouched if t.model in known.SETUP else set())
            seen = without(skip) if len(ranges(skip)) <= MAX_RANGES else "true"
            for c in t.gone:
                expr = text_sql(c, self.ref.columns[t.name][c], "", {})
                rows = f'(SELECT {expr} AS v FROM "{t.name}" t WHERE {seen})'
                selects[f"{t.name}/{c}"] = (
                    "json_build_array(count(*) FILTER (WHERE v <> ''), count(*), "
                    f"count(DISTINCT v)) AS v FROM {rows} t"
                )
        by_name = {t.name: t for t in tables}
        for key, (n, rows, kinds) in self.many(self.ref, selects).items():
            name, column = key.split("/")
            f = self.ref.fields[by_name[name].model][column]
            if n and (f["own"] or n < rows or kinds > 1):
                self.lost(by_name[name].model, f, n)

    def lost(self, model: str, f: dict, records: int) -> None:
        self.lost_fields.append(
            {"model": model, "field": f["name"], "label": f["label"], "records": records,
             "own": f["own"]}
        )  # fmt: skip
