"""The slower half of quality check 13 (compare_values.py): which records differ, and in what.

Only for the columns whose number over the whole table differs: again a number per range of
ids, then one per record in the ranges that differ, then the two values themselves, less what
compare_known.py can explain.
"""

from dataclasses import dataclass, field

from . import compare_known as known
from .compare_sql import few
from .compare_types import same

BUCKET = 20_000  # ids in one range that is read record by record
VALUES_AT_A_TIME = 500  # records whose two values are read and compared here
ENOUGH = 2_000  # differing records of one column: more are not looked for
MAX_RANGES = 1_500  # id ranges left out in one statement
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
        """(SQL for a range of ids, the spots that differ in it); all of them in one range for a
        small table."""
        for window in windows(t.skip):
            if t.top < BUCKET:
                yield self._where(t, window), spots
                continue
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

    def _read(self, t: Table, spot, exprs: list[str], wrong: list[int], found: Difference) -> None:
        """Compare the values themselves of the records in `wrong`."""
        rule = self.known.allow.get((t.name, spot[0]))
        for n in range(0, len(wrong), VALUES_AT_A_TIME):
            where = f"t.id IN ({', '.join(map(str, wrong[n : n + VALUES_AT_A_TIME]))})"
            old, new = (self._rows(t, [exprs[k]], where, k) for k in (0, 1))
            differ = {i: (old[i][0], new[i][0]) for i in old if not same(old[i][0], new[i][0])}
            for i in self._not_known(t, spot[0], differ, rule):
                found.ids.append(i)
                self.sample(t, spot[0], i, *differ[i])
            if len(found.ids) >= ENOUGH:
                found.more = True
                return

    def _not_known(self, t: Table, column: str, differ: dict, rule) -> list[int]:
        """Of the ids whose values differ, those no known difference of the hop explains."""
        left = {i: v for i, v in differ.items() if not (rule and rule(*v))}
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
        mine = [i for i in left if i in t.untouched]
        if mine and self.known.noupdate:
            names = self._xml_ids(t.model)
            for i in mine:
                if any(column in self.known.noupdate.get(x, ()) for x in names.get(i, ())):
                    del left[i]
        rule = self.known.shipped.get((t.name, column)) or self.known.shipped.get((t.name, "*"))
        if rule:
            left = {i: v for i, v in left.items() if i not in t.untouched or not rule(*v)}
        return list(left)

    def _xml_ids(self, model: str) -> dict[int, list[str]]:
        if model not in self._names:
            rows = self.cmp.q(
                "ref",
                "SELECT d.res_id AS id, json_agg(d.module || '.' || d.name) AS names "
                f"FROM ir_model_data d WHERE d.model = '{model}' GROUP BY 1",
            )
            self._names[model] = {r["id"]: r["names"] for r in rows}
        return self._names[model]

    def _rows(self, t: Table, exprs: list[str], where: str, n: int) -> dict[int, list[str]]:
        """Id to the values of `exprs`, in `ref` (0) or `work` (1)."""
        sql = (
            f"SELECT t.id, json_build_array({', '.join(exprs)}) AS v "
            f"FROM {t.rows(n)} t WHERE {where}"
        )
        return {r["id"]: r["v"] for r in self.cmp.q(("ref", "work")[n], sql)}
