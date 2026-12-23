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
from dataclasses import dataclass, field
from pathlib import Path

from . import compare_known as known
from .compare_data import MOVES
from .compare_sql import few
from .compare_types import Side, same, text_sql

RENAMES = json.loads((Path(__file__).parent / "data" / "renames.json").read_text())
BUCKET = 20_000  # ids in one range that is read record by record
VALUES_AT_A_TIME = 500  # records whose two values are read and compared here
ENOUGH = 2_000  # differing records of one column: more are not looked for
NAMED = 25  # records that went with an app, shown by name
MAX_SQL = 90_000  # characters in one statement: it is one argument of a command
MAX_RANGES = 1_500  # id ranges left out in one statement


@dataclass
class Difference:
    table: str
    column: str
    ids: list[int]
    more: bool = False  # `ENOUGH` was reached
    shipped: bool = False  # only on records a module ships and a person had changed

    def say(self, label: str) -> str:
        n = f"{len(self.ids)}{' or more' if self.more else ''}"
        return f"{label} on {n} (ids {few(sorted(self.ids), 5)})"


@dataclass
class Table:
    """One table of the source and where it is in the target."""

    name: str
    now: str
    model: str
    pairs: dict[str, list[str]] = field(default_factory=dict)  # column to where it may be now
    gone: list[str] = field(default_factory=list)
    skip: set[int] = field(default_factory=set)  # ids not compared
    changed_by_person: set[int] = field(default_factory=set)
    only_ref: set[int] = field(default_factory=set)
    top: int = 0  # the highest id in the source: a higher one is new


def ranges(ids: set[int]) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for i in sorted(ids):
        if out and out[-1][1] == i - 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return [(a, b) for a, b in out]


def without(ids: set[int], low: int = 0, high: int | None = None) -> str:
    """SQL on the row `t`: its id is in the window and not one of `ids`."""
    parts = [f"t.id >= {low}"] if low else []
    if high is not None:
        parts.append(f"t.id < {high}")
    for a, b in ranges({i for i in ids if i >= low and (high is None or i < high)}):
        parts.append(f"t.id <> {a}" if a == b else f"t.id NOT BETWEEN {a} AND {b}")
    return " AND ".join(parts) or "true"


def windows(ids: set[int]) -> list[tuple[int, int | None]]:
    """The id space cut so that no window leaves out more than `MAX_RANGES` ranges."""
    cuts = [a for a, _ in ranges(ids)][MAX_RANGES::MAX_RANGES]
    edges = [0, *cuts]
    return list(zip(edges, [*cuts, None], strict=True))


class Values:
    def __init__(self, cmp, hops: list[str]):
        self.cmp, self.hops = cmp, hops
        self.known = known.for_hops(hops)
        self.ref, self.work = Side(cmp, "ref"), Side(cmp, "work")
        self.moves = self._moves()
        self.lost_fields: list[dict] = []  # what the report names: fields the target has not
        self.differences: list[Difference] = []
        self.went: list[tuple[str, str, int]] = []  # model, names, how many: shipped, gone
        self.went_wrong: list[str] = []  # the same, but a person had changed them
        self.links_gone: list[tuple] = []
        self.shipped: dict[str, dict[str, set[int]]] = {}
        self.changed_by_person: dict[str, set[int]] = {}  # model to shipped ids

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
            if model != now and model in known.OTHER_IDS:
                continue
            name, new = self.ref.table_of(model), self.work.table_of(now)
            if not name or not new or "id" not in self.ref.columns[name]:
                continue
            t = Table(name, new, model)
            for column in self.ref.columns[name]:
                if column in known.NOT_VALUES or column not in self.ref.fields[model]:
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

    def many(self, side: Side, selects: dict) -> dict:
        """Run many one-row selects of a json array in as few statements as they fit in."""
        out, batch, size = {}, [], 0

        def flush():
            if batch:
                for r in self.cmp.q(side.db, " UNION ALL ".join(batch)):
                    out[r["k"]] = r["v"]

        for key, sql in selects.items():
            part = f"(SELECT '{key}' AS k, {sql})"
            if batch and size + len(part) > MAX_SQL:
                flush()
                batch, size = [], 0
            batch.append(part)
            size += len(part) + 11
        flush()
        return out

    def _presence(self, tables: list[Table]) -> list[Table]:
        """The tables with records, with the ids to leave out in `skip`."""
        some = self.many(
            self.ref,
            {t.name: f'to_json(EXISTS (SELECT 1 FROM "{t.name}")) AS v' for t in tables},
        )
        tables = [t for t in tables if some.get(t.name)]
        shipped = self.shipped = {s.db: s.shipped() for s in (self.ref, self.work)}
        for t in tables:
            now = self.moves[t.model]
            t.skip |= shipped["ref"].get(t.model, set()) | shipped["work"].get(now, set())
        self._person(tables)
        self._not_on_both(tables)
        return tables

    def _person(self, tables: list[Table]) -> None:
        """Of the shipped records, the ones a person changed: compared, and named apart."""
        with_uid = [t for t in tables if t.skip and "write_uid" in self.ref.columns[t.name]]
        found = self.many(
            self.ref,
            {
                t.name: "coalesce(json_agg(t.id), '[]') AS v FROM (SELECT id FROM "
                f'"{t.name}" WHERE write_uid > 1 LIMIT 100000) t'
                for t in with_uid
            },
        )
        for t in with_uid:
            t.changed_by_person = t.skip & set(found.get(t.name) or [])
            t.skip -= t.changed_by_person
            self.changed_by_person[t.model] = t.changed_by_person

    def _not_on_both(self, tables: list[Table]) -> None:
        sql = (
            "json_build_array(count(*), bit_xor(hashtextextended('', t.id)), max(t.id)) AS v "
            'FROM "{0}" t WHERE t.id <= {1}'
        )
        a = self.many(self.ref, {t.name: sql.format(t.name, 2**31) for t in tables})
        # A new record has a higher id than any the source had, so most are out at once.
        b = self.many(self.work, {t.name: sql.format(t.now, a[t.name][2]) for t in tables})
        for t in tables:
            t.top = a[t.name][2]
            if a[t.name][:2] != b[t.name][:2]:
                t.skip |= self._differ_ids(t, t.top)

    def _differ_ids(self, t: Table, top: int) -> set[int]:
        """The ids up to `top` that only one side has."""
        sides = []
        for side, name in ((self.ref, t.name), (self.work, t.now)):
            sql = (
                f"SELECT t.id / {BUCKET} AS b, bit_xor(hashtextextended('', t.id))::text AS h "
                f'FROM "{name}" t WHERE t.id <= {top} GROUP BY 1'
            )
            sides.append({r["b"]: r["h"] for r in self.cmp.q(side.db, sql)})
        out: set[int] = set()
        for b in sorted(sides[0].keys() | sides[1].keys()):
            if sides[0].get(b) == sides[1].get(b):
                continue
            ids = []
            for side, name in ((self.ref, t.name), (self.work, t.now)):
                sql = (
                    f'SELECT t.id FROM "{name}" t WHERE t.id >= {b * BUCKET} '
                    f"AND t.id < {(b + 1) * BUCKET} AND t.id <= {top}"
                )
                ids.append({r["id"] for r in self.cmp.q(side.db, sql)})
            out |= ids[0] ^ ids[1]
            t.only_ref |= ids[0] - ids[1]
        return out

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
                name = t.name if side is self.ref else t.now
                xors = ", ".join(
                    f"bit_xor(hashtextextended({self._expr(side, t, c, p)}, t.id))::text"
                    for c, p in columns
                )
                selects[key] = (
                    f'json_build_array({xors}) AS v FROM "{name}" t WHERE {self._where(t, window)}'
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

    # -- record by record ----------------------------------------------------------

    def _look(self, t: Table, column: str, place: str) -> Difference | None:
        """The records whose `column` is not the same in `place`, known differences out."""
        allow = self.known.allow.get((t.name, column))
        if allow is known.ANY:
            return None
        ids: list[int] = []
        mine, theirs = (
            self._expr(self.ref, t, column, place),
            self._expr(self.work, t, column, place),
        )
        for window in windows(t.skip):
            sums = []
            for side, name, expr in ((self.ref, t.name, mine), (self.work, t.now, theirs)):
                sql = (
                    f"SELECT t.id / {BUCKET} AS b, bit_xor(hashtextextended({expr}, t.id))::text "
                    f'AS h FROM "{name}" t WHERE {self._where(t, window)} GROUP BY 1'
                )
                sums.append({r["b"]: r["h"] for r in self.cmp.q(side.db, sql)})
            for b in sorted(sums[0]):
                if sums[0][b] == sums[1].get(b):
                    continue
                where = (
                    f"{self._where(t, window)} AND t.id >= {b * BUCKET} "
                    f"AND t.id < {(b + 1) * BUCKET}"
                )
                differ = self._rows(t, f"hashtextextended({mine}, 0)::text", where, self.ref)
                now = self._rows(t, f"hashtextextended({theirs}, 0)::text", where, self.work)
                wrong = [i for i, h in differ.items() if now.get(i) != h]
                for n in range(0, len(wrong), VALUES_AT_A_TIME):
                    where = f"t.id IN ({', '.join(map(str, wrong[n : n + VALUES_AT_A_TIME]))})"
                    old = self._rows(t, mine, where, self.ref)
                    new = self._rows(t, theirs, where, self.work)
                    for i in old:
                        if same(old[i], new[i]) or (allow and allow(old[i], new[i])):
                            continue
                        ids.append(i)
                        self.sample(t, column, i, old[i], new[i])
                    if len(ids) >= ENOUGH:
                        return Difference(t.name, column, ids, more=True)
        return Difference(t.name, column, ids) if ids else None

    def _rows(self, t: Table, expr: str, where: str, side: Side) -> dict[int, str]:
        name = t.name if side is self.ref else t.now
        sql = f'SELECT t.id, {expr} AS v FROM "{name}" t WHERE {where}'
        return {r["id"]: r["v"] for r in self.cmp.q(side.db, sql)}

    def sample(self, t, column, i, old, new) -> None:
        """A hook for the person who measures a hop: never in a report, it is their data."""

    def sample_links(self, model, name, lost, made) -> None:
        """The same, for links."""

    def run(self) -> None:
        tables = self._presence(self.tables())
        for (name, column), places in self._hashes(tables).items():
            t = next(t for t in tables if t.name == name)
            found = [self._look(t, column, p) for p in places]
            if not all(found):
                continue
            best = min(found, key=lambda d: len(d.ids))
            people = set(best.ids) <= t.changed_by_person
            best.shipped = people
            if not people:
                best.ids = [i for i in best.ids if i not in t.changed_by_person]
            self.differences.append(best)
        self._gone_fields(tables)
        self._went(tables)
        self.compared = (len(tables), sum(len(t.pairs) for t in tables))
        self.all_tables = tables

    def not_there(self) -> dict[str, list[str]]:
        """Model (its new name) to the fields the source had and the target has not."""
        out = {}
        for old, new in self.moves.items():
            names = sorted(self.ref.fields[old].keys() - self.work.fields[new].keys())
            if names:
                out[new] = names
        return out

    def _went(self, tables: list[Table]) -> None:
        """Records an app shipped that are gone: named, and wrong when a person changed one."""
        owned = self.ref.owned()
        for t in tables:
            went = t.only_ref & owned.get(t.model, set())
            if not went or t.model.startswith(known.PROGRAM):
                continue
            if changed := went & t.changed_by_person:
                self.went_wrong.append(
                    f"{len(changed)} {t.model} you had changed are gone: ids {few(changed)}"
                )
            columns = self.ref.columns[t.name]
            label = next((c for c in ("complete_name", "name") if c in columns), "id")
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
        """Fields the target does not have, with how many of the records had a value."""
        selects = {}
        for t in tables:
            for c in t.gone:
                seen = without(t.skip) if len(ranges(t.skip)) <= MAX_RANGES else "true"
                expr = text_sql(c, self.ref.columns[t.name][c], "", {})
                selects[f"{t.name}/{c}"] = (
                    f"to_json(count(*)) AS v FROM \"{t.name}\" t WHERE {seen} AND {expr} <> ''"
                )
        by_name = {t.name: t for t in tables}
        for key, n in self.many(self.ref, selects).items():
            name, column = key.split("/")
            if n:
                f = self.ref.fields[by_name[name].model][column]
                self.lost_fields.append(
                    {"model": by_name[name].model, "field": column, "label": f["label"],
                     "records": n, "own": f["own"]}
                )  # fmt: skip
