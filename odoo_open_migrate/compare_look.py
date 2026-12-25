"""The slower half of quality check 13 (compare_values.py): which records differ, and in what.

Only for the columns whose number over the whole table differs: again a number per range of
ids, then one per record in the ranges that differ, then the two values themselves, less what
compare_known.py can explain.
"""

from dataclasses import dataclass, field

from . import compare_known as known
from .compare_sql import few
from .compare_types import same
from .runner import RunError

BUCKET = 20_000  # ids in one range that is read record by record
VALUES_AT_A_TIME = 500  # records whose two values are read and compared here
ENOUGH = 2_000  # differing records of one column: more are not looked for
MAX_RANGES = 1_500  # id ranges left out in one statement
COLUMNS_AT_A_TIME = 40
LONG = ("text", "jsonb", "json", "bytea")  # a value can be a whole page
HASH = "hashtextextended({}, 0)::text"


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
    source: str = ""  # SQL: the rows of `now`, under the source's id when the hop gave new ones
    pairs: dict[str, list[str]] = field(default_factory=dict)  # column to where it may be now
    gone: list[str] = field(default_factory=list)
    skip: set[int] = field(default_factory=set)  # ids not compared
    changed_by_person: set[int] = field(default_factory=set)
    untouched: set[int] = field(default_factory=set)  # a module's, never changed by a person
    only_ref: set[int] = field(default_factory=set)
    count: int = 0  # records in the source
    top: int = 0  # the highest id in the source: a higher one is new

    def rows(self, n: int) -> str:
        """SQL: the rows in `ref` (0) or `work` (1)."""
        return self.source if n else f'"{self.name}"'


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


def _in(ids: list[int]) -> str:
    return f"t.id IN ({', '.join(map(str, ids))})"


def _by_id(expr: str, rows: str, where: str) -> str:
    return f"coalesce(json_object_agg(t.id, {expr}), '{{}}') AS v FROM {rows} t WHERE {where}"


class Look:
    """The part of `Values` that reads record by record."""

    def _look(self, t: Table, spots: list[tuple[str, str]]) -> dict[tuple, Difference]:
        """The records on which each of `spots` (column, place) differs, known ones out."""
        spots = [s for s in spots if self.known.allow.get((t.name, s[0])) is not known.ANY]
        exprs = {s: [self._expr(side, t, *s) for side in (self.ref, self.work)] for s in spots}
        found = {s: Difference(t.name, s[0], []) for s in spots}
        for where, here in self._ranges(t, spots, exprs):
            open_ = [s for s in here if not found[s].more]
            if not open_:
                continue
            hashes = [
                self._rows(
                    t, [f"hashtextextended({exprs[s][n]}, 0)::text" for s in open_], where, n
                )
                for n in (0, 1)
            ]
            for k, spot in enumerate(open_):
                wrong = [
                    i for i, h in hashes[0].items() if i in hashes[1] and hashes[1][i][k] != h[k]
                ]
                self._read(t, spot, exprs[spot], wrong, found[spot])
        return found

    def _ranges(self, t: Table, spots, exprs):
        """(SQL for a range of ids, the spots that differ in it)."""
        for window in windows(t.skip):
            sums = []
            for n in (0, 1):
                xors = ", ".join(
                    f"bit_xor(hashtextextended({exprs[s][n]}, t.id))::text" for s in spots
                )
                sql = (
                    f"SELECT t.id / {BUCKET} AS b, json_build_array({xors}) AS h "
                    f"FROM {t.rows(n)} t WHERE {self._where(t, window)} GROUP BY 1"
                )
                sums.append({r["b"]: r["h"] for r in self.cmp.q(("ref", "work")[n], sql)})
            for b in sorted(sums[0]):
                old, new = sums[0][b], sums[1].get(b) or [None] * len(spots)
                here = [s for k, s in enumerate(spots) if old[k] != new[k]]
                if here:
                    low, high = b * BUCKET, (b + 1) * BUCKET
                    yield f"{self._where(t, window)} AND t.id >= {low} AND t.id < {high}", here

    def _look_small(self, jobs: list[tuple[Table, list]]) -> list[dict[tuple, Difference]]:
        """`_look` for many small tables at once, in few statements."""
        jobs = [
            (t, [s for s in spots if self.known.allow.get((t.name, s[0])) is not known.ANY])
            for t, spots in jobs
        ]
        found = [{s: Difference(t.name, s[0], []) for s in spots} for t, spots in jobs]
        parts, sizes = {}, {}
        for k, (t, spots) in enumerate(jobs):
            for i in range(0, len(spots), COLUMNS_AT_A_TIME):
                for w, window in enumerate(windows(t.skip)):
                    some = spots[i : i + COLUMNS_AT_A_TIME]
                    parts[f"{k}/{i}/{w}"] = (k, some, self._where(t, window))
                    sizes[f"{k}/{i}/{w}"] = t.count * 24 * len(some)
        hashes = []
        for n, side in enumerate((self.ref, self.work)):
            selects = {}
            for key, (k, some, where) in parts.items():
                each = ", ".join(HASH.format(self._expr(side, jobs[k][0], *s)) for s in some)
                selects[key] = _by_id(f"json_build_array({each})", jobs[k][0].rows(n), where)
            hashes.append(self.many(side, selects, sizes))
        reads, sizes = {}, {}
        for key, (k, some, _where) in parts.items():
            old, new = hashes[0][key], hashes[1][key]
            for c, spot in enumerate(some):
                wrong = [int(i) for i in old if i in new and old[i][c] != new[i][c]]
                for m in range(0, len(wrong), VALUES_AT_A_TIME):
                    chunk = wrong[m : m + VALUES_AT_A_TIME]
                    reads[f"{len(reads)}"] = (k, spot, chunk)
                    long = self.ref.columns[jobs[k][0].name][spot[0]] in LONG
                    sizes[f"{len(reads) - 1}"] = len(chunk) * (4000 if long else 100)
        values = []
        for n, side in enumerate((self.ref, self.work)):
            selects = {
                key: _by_id(self._expr(side, jobs[k][0], *spot), jobs[k][0].rows(n), _in(chunk))
                for key, (k, spot, chunk) in reads.items()
            }
            values.append(self.many(side, selects, sizes))
        for key, (k, spot, chunk) in reads.items():
            t = jobs[k][0]
            if values[0][key] is None or values[1][key] is None:  # too much for one answer
                exprs = [self._expr(side, t, *spot) for side in (self.ref, self.work)]
                self._read(t, spot, exprs, chunk, found[k][spot])
                continue
            old, new = ({int(i): v for i, v in side[key].items()} for side in values)
            self._settle(t, spot, old, new, found[k][spot])
        return found

    def _read(self, t: Table, spot, exprs: list[str], wrong: list[int], found: Difference) -> None:
        """Compare the values themselves of the records in `wrong`."""
        long = self.ref.columns[t.name][spot[0]] in LONG
        step = VALUES_AT_A_TIME * (1 if long else 10)
        for n in range(0, len(wrong), step):
            chunk = wrong[n : n + step]
            try:
                old, new = (self._rows(t, [exprs[k]], _in(chunk), k) for k in (0, 1))
            except RunError as exc:
                if exc.reason != "query_too_big":
                    raise
                if len(chunk) == 1:  # one value of many megabytes: its number differs
                    found.ids += chunk
                    continue
                half = len(chunk) // 2
                self._read(t, spot, exprs, chunk[:half], found)
                self._read(t, spot, exprs, chunk[half:], found)
                continue
            self._settle(
                t, spot, {i: v[0] for i, v in old.items()}, {i: v[0] for i, v in new.items()}, found
            )
            if len(found.ids) >= ENOUGH:
                found.more = True
                return

    def _settle(self, t: Table, spot, old: dict, new: dict, found: Difference) -> None:
        differ = {i: (v, new[i]) for i, v in old.items() if i in new and not same(v, new[i])}
        rule = self.known.allow.get((t.name, spot[0]))
        for i in self._not_known(t, spot[0], differ, rule):
            found.ids.append(i)
            self.sample(t, spot[0], i, *differ[i])

    def _not_known(self, t: Table, column: str, differ: dict, rule) -> list[int]:
        """Of the ids whose values differ, those no known difference of the hop explains."""
        named = self.opened.named.get((t.name, column), ()) if self.opened else ()
        left = {i: v for i, v in differ.items() if i not in named and not (rule and rule(*v))}
        link = self.ref.fields[t.model].get(column, {}).get("relation")
        if link and link in self.went_ids:  # what it pointed to went, and is named itself
            anyone = (t.name, column) in self.known.went
            left = {
                i: (old, new)
                for i, (old, new) in left.items()
                if not (
                    old.isdigit()
                    and int(old) in self.went_ids[link]
                    and (anyone or i in t.untouched)
                )
            }
        if any(i in t.untouched for i in left):
            again = self._written_again().get(t.model, {})
            setup = t.model in known.SETUP and (t.name, column) not in known.STRICT
            rule = known.ANY if setup else self.known.shipped.get(t.name)
            left = {
                i: v
                for i, v in left.items()
                if i not in t.untouched or not (column in again.get(i, ()) or (rule and rule(*v)))
            }
        if (t.name, column) in self.known.chart:
            from_chart = left.keys() & self._chart(t.model)
            if from_chart:
                said = self.renamed.setdefault((t.name, column), [])
                said += [left[i] for i in sorted(from_chart)]
            left = {i: v for i, v in left.items() if i not in from_chart}
        return list(left)

    def _chart(self, model: str) -> set[int]:
        """The records that came with a country's chart of accounts: `<company>_<name>`, and
        in 16.0 a tax group, which every company shares, by the name in its own app."""
        sql = (
            f"SELECT DISTINCT d.res_id AS id FROM ir_model_data d WHERE d.model = '{model}' "
            "AND (d.module LIKE 'l10n%' OR (d.module = 'account' AND d.name ~ '^[0-9]+_'))"
        )
        return {r["id"] for r in self.cmp.q("ref", sql)}

    def _written_again(self) -> dict[str, dict[int, set[str]]]:
        """Model to id to the fields OpenUpgrade writes again on it, whoever had it."""
        if self._again is None:
            self._again = {}
            fields: dict[str, set[str]] = {}  # by name alone: a record can go to another app
            for name, some in self.known.noupdate.items():
                fields.setdefault(name.split(".", 1)[1], set()).update(some)
            names = sorted(n for n in fields if "'" not in n)
            for n in range(0, len(names), 1000):
                some = ", ".join(f"'{x}'" for x in names[n : n + 1000])
                sql = f"SELECT model, res_id AS id, name FROM ir_model_data WHERE name IN ({some})"
                for r in [*self.cmp.q("ref", sql), *self.cmp.q("work", sql)]:
                    ids = self._again.setdefault(r["model"], {})
                    ids.setdefault(r["id"], set()).update(fields[r["name"]])
            for i, some in self._again.get("product.product", {}).items():
                template = self.template_of.get(i)
                self._again.setdefault("product.template", {}).setdefault(template, set()).update(
                    some
                )
        return self._again

    def _rows(self, t: Table, exprs: list[str], where: str, n: int) -> dict[int, list[str]]:
        """Id to the values of `exprs`, in `ref` (0) or `work` (1)."""
        sql = (
            f"SELECT t.id, json_build_array({', '.join(exprs)}) AS v "
            f"FROM {t.rows(n)} t WHERE {where}"
        )
        return {r["id"]: r["v"] for r in self.cmp.q(("ref", "work")[n], sql)}
