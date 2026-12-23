"""The quality checks of docs/plan.md section 5 that one worker can run (1 to 8).

Each compares `ref` (the backup as restored) with `work` (upgraded) through
`runner.query`, read-only, or reads the hop logs. A check returns
`{n, name, ok, detail}`; `detail` names ids, model names and counts, never
a customer's values. Checks 9 and 10 are not in v1 (`ok=None`); 11 and 12
belong to the pipeline.

**Whose records.** Odoo removes records a module stops declaring (its demo
and data records, which carry an xml id of that module), and the upgrade
writes rows of its own (asset bundles, chatter on its own records). Neither
is the customer's data. Checks 1 and 5 therefore count the customer's
records: those no installed module owns (no xml id of a module listed in
`ir_module_module`; `__import__` and `__export__` ids are the customer's),
and, for rows attached to a record (`res_model`/`model` with `res_id`, as
chatter and attachments are), only those attached to such a record.

**Check 1, the rule.** Per model present on both sides (minus `TECHNICAL`),
the count of the customer's records must be equal. A model on one side only
(removed, renamed or merged by the hop) is listed with its count and does
not fail the check. A count that differs is *explained*, and listed without
failing, when a model with records only in the source is moved into it
(`MOVES`: OpenUpgrade's `upgrade_analysis.txt` "renamed to" and "merged to"
lines of each hop, plus the merges its scripts do); then the target must
hold at least the records of both. A model new in the target that
records move into must hold at least the records moved there. A count that
differs while the records themselves are all there (compare_records.py) is
listed too. Every other difference fails the check. A move that carries only some rows (`PARTIAL`)
is listed and not counted. `TECHNICAL`, `MOVES` and `PARTIAL` are in compare_data.py.
Check 4 is in compare_stock.py.

**Time.** The checks read every row of big tables, so they run with their
own statement timeout (`CHECK_TIMEOUT_MS`), not the 60 s of the agent's
queries; a table with more than `BIG_TABLE` rows is counted in a statement
of its own. A check that still runs out of time reports `ok=None` with
`check_timeout`, and one whose query PostgreSQL refuses with `check_failed`:
an upgrade that worked is not thrown away for a check that could not finish.
"""

import logging
import re
from pathlib import Path

from . import compare_enterprise, compare_stock
from .compare_data import ADDED, MOVES, ONLY, PARTIAL, TECHNICAL
from .compare_records import explain
from .recipe import Recipe
from .runner import RunError, logtail

log = logging.getLogger(__name__)

__all__ = ["MOVES", "PARTIAL", "TECHNICAL", "Compare", "check", "quality"]

BIG = 1_000_000
CHUNK = 60
CHUNK_LEAVING = 4  # with Enterprise's modules named in every count: one argument of `psql -c`
BUCKET = 5000
MAX_BUCKETS = 20  # check 5 looks into at most this many buckets that differ
BIG_TABLE = 1_000_000  # rows (pg_class.reltuples): counted in a statement of its own
CHECK_TIMEOUT_MS = 30 * 60 * 1000
SHOW = 8

_MODEL = re.compile(r"^[a-z0-9_.]+$")


def _owned(model: str, leaving=(), alias: str = "t") -> str:
    """SQL: the row `alias` of `model` has an xml id of an installed module."""
    return (
        "EXISTS (SELECT 1 FROM ir_model_data d JOIN ir_module_module mm ON mm.name = d.module "
        f"WHERE d.model = {model} AND d.res_id = {alias}.id"
        f"{compare_enterprise.keeps_sql(leaving, 'd.module', 'd.model')})"
    )


def _parent_owned(column: str, leaving=(), alias: str = "t") -> str:
    """SQL: the record the row `alias` is attached to has an xml id of an installed module."""
    return (
        "EXISTS (SELECT 1 FROM ir_model_data p JOIN ir_module_module pm ON pm.name = p.module "
        f"WHERE p.model = {alias}.{column} AND p.res_id = {alias}.res_id"
        f"{compare_enterprise.keeps_sql(leaving, 'p.module', 'p.model')})"
    )


# The customer's files: stored, not a generated asset (those have a url), on no record of a module.
def _attachments(leaving=()) -> str:
    return (
        "t.type = 'binary' AND t.url IS NULL AND coalesce(t.res_model, '') <> 'ir.ui.view' "
        f"AND NOT {_owned(repr('ir.attachment'), leaving)} "
        f"AND NOT {_parent_owned('res_model', leaving)}"
    )


def check(n: int, name: str, ok: bool | None, detail: str) -> dict:
    return {"n": n, "name": name, "ok": ok, "detail": detail}


def _few(items, show: int = SHOW) -> str:
    items = list(items)
    more = f" and {len(items) - show} more" if len(items) > show else ""
    return ", ".join(str(i) for i in items[:show]) + more


class Compare:
    def __init__(self, runner, job_dir: Path, leaving: tuple[str, ...] = ()):
        self.runner, self.job_dir = runner, Path(job_dir)
        self.leaving = leaving  # Enterprise's modules, taken out (compare_enterprise.py)
        self._dead: set[str] | None = None
        self._tables: dict[str, set[str]] = {}
        self._attached: dict[str, dict[str, str]] = {}
        self._models: dict[str, set[str]] = {}
        self._rows: dict[str, dict[str, float]] = {}

    def q(self, db: str, sql: str, limit: int = BIG) -> list[dict]:
        return self.runner.query(self.job_dir, db, sql, limit, timeout_ms=CHECK_TIMEOUT_MS)

    def tables(self, db: str) -> set[str]:
        if db not in self._tables:
            rows = self.q(
                db,
                "SELECT c.relname AS t, c.reltuples AS r FROM pg_class c "
                "JOIN pg_namespace s ON s.oid = c.relnamespace "
                "WHERE s.nspname = 'public' AND c.relkind = 'r'",
            )
            self._tables[db] = {r["t"] for r in rows}
            self._rows[db] = {r["t"]: float(r.get("r") or 0) for r in rows}
        return self._tables[db]

    def big(self, db: str, table: str) -> bool:
        """PostgreSQL's estimate says the table has more than `BIG_TABLE` rows."""
        self.tables(db)
        return self._rows[db].get(table, 0) > BIG_TABLE

    def attached(self, db: str) -> dict[str, str]:
        """Tables whose rows hang on a record: table to the column naming the record's model."""
        if db not in self._attached:
            rows = self.q(
                db,
                "SELECT table_name AS t, string_agg(column_name, ',') AS c "
                "FROM information_schema.columns WHERE table_schema = 'public' "
                "AND column_name IN ('res_model', 'model', 'res_id') GROUP BY 1",
            )
            out = {}
            for r in rows:
                cols = set(r["c"].split(","))
                if "res_id" in cols and cols & {"res_model", "model"}:
                    out[r["t"]] = "res_model" if "res_model" in cols else "model"
            self._attached[db] = out
        return self._attached[db]

    def both(self, *tables: str) -> bool:
        return all(t in self.tables("ref") and t in self.tables("work") for t in tables)

    def keyed(self, db: str, sql: str, key: tuple[str, ...]) -> dict:
        return {tuple(r[k] for k in key): r for r in self.q(db, sql)}

    # -- 1 ----------------------------------------------------------------------

    def models(self, db: str) -> set[str]:
        """Stored models of `db` with a table named after them, `TECHNICAL` left out."""
        if db not in self._models:
            rows = self.q(db, "SELECT model FROM ir_model WHERE transient IS NOT TRUE")
            tables = self.tables(db)
            self._models[db] = {
                r["model"]
                for r in rows
                if _MODEL.match(r["model"]) and r["model"].replace(".", "_") in tables
            } - TECHNICAL
        return self._models[db]

    def customers(self, db: str, model: str) -> str:
        """SQL: the row `t` of `model` is the customer's (see the module's docstring)."""
        where = f"NOT {_owned(repr(model), self.leaving)}"
        if model in ONLY:
            where += f" AND {compare_enterprise.only(ONLY[model], self.leaving)}"
        column = self.attached(db).get(model.replace(".", "_"))
        if not column:
            return where
        where += f" AND NOT {_parent_owned(column, self.leaving)}"
        return where + compare_enterprise.not_on_dead(self, column)

    def dead(self) -> set[str]:
        """The models that left with Enterprise's modules."""
        if self._dead is None:
            self._dead = compare_enterprise.dead_models(self)
        return self._dead

    def counts(self, db: str, models: list[str]) -> dict[str, int]:
        """The customer's records per model (see the module's docstring)."""
        out: dict[str, int] = {}

        def part(m: str) -> str:
            table, where = m.replace(".", "_"), self.customers(db, m)
            return f"SELECT '{m}' AS model, count(*) AS n FROM \"{table}\" t WHERE {where}"

        big = [m for m in models if self.big(db, m.replace(".", "_"))]
        small = [m for m in models if m not in big]
        size = CHUNK_LEAVING if self.leaving else CHUNK
        groups = [small[i : i + size] for i in range(0, len(small), size)] + [[m] for m in big]
        for group in groups:
            rows = self.q(db, " UNION ALL ".join(part(m) for m in group))
            out.update({r["model"]: r["n"] for r in rows})
        return out

    def added(self, model: str) -> int:
        """How many rows more `work` has of the ones OpenUpgrade adds itself (`ADDED`)."""
        table = model.replace(".", "_")
        sql = f'SELECT count(*) AS n FROM "{table}" t WHERE {ADDED[model]}'
        ref, work = (self.q(db, sql)[0]["n"] for db in ("ref", "work"))
        return work - ref

    def records(self) -> dict:
        ref, work = self.models("ref"), self.models("work")
        a = self.counts("ref", sorted(ref))
        b = self.counts("work", sorted(work))
        gone = {m: a[m] for m in sorted(ref - work)}
        into: dict[str, list[str]] = {}
        for m, count in gone.items():
            dest = MOVES.get(m)
            for _ in range(3):  # over several hops a model can move twice
                if dest in MOVES and dest not in work:
                    dest = MOVES[dest]
            if count and dest:
                into.setdefault(dest, []).append(m)
        bad, explained = [], []
        for m in sorted(ref & work):
            if a[m] == b[m]:
                continue
            line = f"{m} {a[m]} to {b[m]}"
            sources = into.get(m, [])
            if sources and b[m] >= a[m] + sum(gone[s] for s in sources if s not in PARTIAL):
                explained.append(f"{line} (from {', '.join(sources)})")
            elif m in ADDED and b[m] > a[m] and self.added(m) == b[m] - a[m]:
                explained.append(f"{line} (added by OpenUpgrade)")
            elif why := explain(self, m, a[m], b[m]):
                explained.append(f"{line} ({why})")
            else:
                bad.append(line)
        # A destination new in the target: it holds at least what was moved into it.
        for dest in sorted(set(into) & (work - ref)):
            moved = sum(gone[s] for s in into[dest] if s not in PARTIAL)
            line = f"{dest} {moved} to {b.get(dest, 0)} (from {', '.join(into[dest])})"
            if all(s in PARTIAL for s in into[dest]):
                line = f"{dest} {b.get(dest, 0)} (part of {', '.join(into[dest])})"
            (explained if b.get(dest, 0) >= moved else bad).append(line)
        detail = f"{len(ref & work)} models counted"
        if bad:
            detail += f"; {len(bad)} differ: {_few(bad)}"
        if explained:
            detail += f"; moved by the hop: {_few(explained)}"
        with_records = [f"{m} ({n})" for m, n in gone.items() if n]
        if with_records:
            detail += f"; only in the source, with records: {_few(with_records)}"
        if len(gone) > len(with_records):
            detail += f"; only in the source, empty: {len(gone) - len(with_records)}"
        if work - ref:
            detail += f"; new in the target: {len(work - ref)}"
        return check(1, "Records per model", not bad, detail)

    # -- 2, 3, 4 ------------------------------------------------------------------

    def present(self, *models: str) -> bool:
        """The models exist on both sides (a table left behind by the hop does not count)."""
        return all(m in self.models("ref") and m in self.models("work") for m in models)

    def _same(self, n: int, name: str, models: tuple[str, ...], sql: str, key, what: str) -> dict:
        if not self.present(*models):
            return check(n, name, True, f"nothing to compare: {models[0]} is not on both sides")
        a, b = self.keyed("ref", sql, key), self.keyed("work", sql, key)
        diff = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
        detail = f"{len(a)} {what} compared"
        if diff:
            shown = ["/".join(str(x) for x in k) for k in diff]
            detail += f"; {len(diff)} differ ({'/'.join(key)}): {_few(shown)}"
        return check(n, name, not diff, detail)

    def trial_balance(self) -> dict:
        sql = (
            "SELECT company_id, account_id, to_char(date, 'YYYY-MM') AS month, "
            "round(sum(debit), 2)::text AS debit, round(sum(credit), 2)::text AS credit "
            "FROM account_move_line WHERE parent_state = 'posted' GROUP BY 1, 2, 3"
        )
        key = ("company_id", "account_id", "month")
        # Per month: equal per month is equal per any fiscal year.
        return self._same(2, "Trial balance", ("account.move.line",), sql, key, "account months")

    def open_items(self) -> dict:
        sql = (
            "SELECT l.company_id, l.partner_id, a.account_type, "
            "round(sum(l.amount_residual), 2)::text AS residual, "
            # An item too far paid hides one still open in the sum, not in this.
            "round(sum(abs(l.amount_residual)), 2)::text AS items "
            "FROM account_move_line l JOIN account_account a ON a.id = l.account_id "
            "WHERE l.parent_state = 'posted' "
            "AND a.account_type IN ('asset_receivable', 'liability_payable') "
            "GROUP BY 1, 2, 3 HAVING round(sum(abs(l.amount_residual)), 2) <> 0"
        )
        key = ("company_id", "partner_id", "account_type")
        models = ("account.move.line", "account.account")
        return self._same(3, "Open receivables and payables", models, sql, key, "open balances")

    def stock(self) -> dict:
        return compare_stock.stock(self)

    # -- 5 --------------------------------------------------------------------------

    def attachments(self) -> dict:
        if not self.both("ir_attachment"):
            return check(5, "Attachments", False, "ir_attachment is missing")
        files = _attachments(self.leaving) + compare_enterprise.not_on_dead(self, "res_model")
        buckets = (
            f"SELECT id / {BUCKET} AS b, count(*) AS n, "
            "md5(string_agg(id::text || ':' || coalesce(checksum, ''), ',' ORDER BY id)) AS h "
            f"FROM ir_attachment t WHERE {files} GROUP BY 1"
        )
        a, b = self.keyed("ref", buckets, ("b",)), self.keyed("work", buckets, ("b",))
        total = sum(r["n"] for r in a.values())
        missing, changed = [], []
        differ = [key for key, row in sorted(a.items()) if b.get(key, {}).get("h") != row["h"]]
        for key in differ[:MAX_BUCKETS]:
            low = int(key[0]) * BUCKET  # a range, so the index on id is used
            rows = (
                f"SELECT id, coalesce(checksum, '') AS c FROM ir_attachment t "
                f"WHERE t.id >= {low} AND t.id < {low + BUCKET} AND {files}"
            )
            old = {r["id"]: r["c"] for r in self.q("ref", rows)}
            new = {r["id"]: r["c"] for r in self.q("work", rows)}
            missing += [i for i in old if i not in new]
            changed += [i for i in old if i in new and new[i] != old[i]]
        detail = f"{total} of the customer's attachments compared by checksum"
        if missing:
            detail += f"; {len(missing)} missing: ids {_few(sorted(missing))}"
        if changed:
            detail += f"; {len(changed)} with another checksum: ids {_few(sorted(changed))}"
        rest = len(differ) - MAX_BUCKETS
        if rest > 0:
            detail += f"; {rest} more ranges of {BUCKET} ids differ, not looked into"
        detail += "; files on disk are not opened in v1"
        ok = False if missing or changed else (None if rest > 0 else True)
        return check(5, "Attachments", ok, detail)

    # -- 6 --------------------------------------------------------------------------

    def users(self) -> dict:
        """Users, their companies and their groups. A user a module owns that was not active
        (the template users, like base.default_user that 19.0 drops) may go; no other."""
        users = f"SELECT id, login, active, {_owned(repr('res.users'))} AS owned FROM res_users t"
        a, b = self.keyed("ref", users, ("id",)), self.keyed("work", users, ("id",))
        problems = []
        template = {k for k, r in a.items() if k not in b and r["owned"] and not r["active"]}
        gone = sorted(k[0] for k in a if k not in b and k not in template)
        changed = sorted(k[0] for k in a if k in b and a[k] != b[k])
        if gone:
            problems.append(f"users gone: ids {_few(gone)}")
        if changed:
            problems.append(f"login or active changed: ids {_few(changed)}")
        skip = {k[0] for k in template}
        rel = "SELECT user_id, cid FROM res_company_users_rel"
        ca, cb = (
            self.keyed("ref", rel, ("user_id", "cid")),
            self.keyed("work", rel, ("user_id", "cid")),
        )
        lost_c = sorted({k[0] for k in ca if k not in cb and k[0] not in skip})
        if lost_c:
            problems.append(f"lost a company: user ids {_few(lost_c)}")
        # Effective groups (implied ones included), by xml id: 19.0 stores only the explicit ones.
        groups = (
            "WITH RECURSIVE eff(uid, gid) AS (SELECT uid, gid FROM res_groups_users_rel UNION "
            "SELECT e.uid, i.hid FROM eff e JOIN res_groups_implied_rel i ON i.gid = e.gid) "
            "SELECT DISTINCT e.uid, d.module || '.' || d.name AS g FROM eff e "
            "JOIN ir_model_data d ON d.model = 'res.groups' AND d.res_id = e.gid"
        )
        ga, gb = self.keyed("ref", groups, ("uid", "g")), self.keyed("work", groups, ("uid", "g"))
        exists = {
            r["g"]
            for r in self.q(
                "work",
                "SELECT module || '.' || name AS g FROM ir_model_data WHERE model = 'res.groups'",
            )
        }
        lost = [k for k in ga if k not in gb and k[1] in exists and k[0] not in skip]
        if lost:
            names = sorted({k[1] for k in lost})
            problems.append(f"{len(lost)} group memberships lost, of {_few(names, 4)}")
        dropped = sorted({k[1] for k in ga if k[1] not in exists})
        detail = f"{len(a)} users, {len(ga)} effective group memberships compared"
        if problems:
            detail += "; " + "; ".join(problems)
        if dropped:
            detail += f"; {len(dropped)} groups not in the target version: {_few(dropped, 4)}"
        if template:
            detail += f"; inactive template users dropped by the hop: ids {_few(sorted(skip))}"
        return check(6, "Users, groups and companies", not problems, detail)

    # -- 7, 8 ------------------------------------------------------------------------

    @staticmethod
    def log(hop_logs: list[Path]) -> dict:
        errors, warnings, kept, missing, own = 0, 0, 0, [], []
        shown: list[tuple[str, str]] = []
        for n, path in enumerate(hop_logs, 1):
            path = Path(path)
            if not path.exists():
                missing.append(path.name)
                continue
            n_errors, n_warnings, first, by_hand, n_kept = logtail.scan(
                path, keep=3, last=n == len(hop_logs)
            )
            kept += n_kept
            own += by_hand
            errors += n_errors
            warnings += n_warnings
            shown += [(path.stem, line) for line in first]
        detail = f"{errors} error lines, {warnings} warnings in {len(hop_logs)} hop logs"
        if kept:
            detail += f"; {kept} obsolete records kept, something still refers to them"
        if missing:
            detail += f"; no log for {_few(missing)}"
        if errors:
            lines = [f"{hop}: {logtail.redact(line)[:200]}" for hop, line in shown[:3]]
            detail += "; first: " + " | ".join(lines)
        if own:
            detail = f"{' | '.join(own)}; {detail}"
        ok = not errors and not missing and not own and bool(hop_logs)
        return check(7, "Upgrade log", ok, detail)

    def modules(self) -> dict:
        recipe = Recipe.load(self.job_dir / "recipe.json")
        dropped = {f.body.strip() for f in recipe.fixes if f.approved and f.kind == "uninstall"}
        renamed = {}
        for f in recipe.fixes:
            if f.approved and f.kind == "rename" and len(f.body.split()) == 2:
                old, new = f.body.split()
                renamed[old] = new
        ref = {
            r["name"]
            for r in self.q("ref", "SELECT name FROM ir_module_module WHERE state = 'installed'")
        }
        work = {
            r["name"]: r["state"]
            for r in self.q("work", "SELECT name, state FROM ir_module_module")
        }
        pending = sorted(
            f"{m} ({s})" for m, s in work.items() if s in ("to upgrade", "to install", "to remove")
        )
        lost, gone = [], []
        for name in sorted(ref - dropped - set(self.leaving)):
            name = renamed.get(name, name)
            state = work.get(name)
            if state is None:
                gone.append(name)
            elif state != "installed":
                lost.append(f"{name} ({state})")
        installed = sum(1 for s in work.values() if s == "installed")
        detail = f"{installed} apps installed"
        if pending:
            detail += f"; pending: {_few(pending)}"
        if lost:
            detail += f"; no longer installed: {_few(lost)}"
        if gone:
            detail += f"; renamed or merged by the hop: {_few(gone)}"
        if dropped:
            detail += f"; left out by the recipe: {_few(sorted(dropped))}"
        return check(8, "Apps installed", not (pending or lost), detail)


# A query's reason to stop, and what the check then says.
NOT_FINISHED = {"query_timeout": "check_timeout", "query_failed": "check_failed"}


def quality(runner, job_dir: Path, hop_logs: list[Path], leaving=()) -> list[dict]:
    """Checks 1 to 10 of docs/plan.md section 5, in order. `leaving`: Enterprise's modules."""
    c = Compare(runner, job_dir, tuple(leaving))
    steps = [
        (1, "Records per model", c.records),
        (2, "Trial balance", c.trial_balance),
        (3, "Open receivables and payables", c.open_items),
        (4, "Stock", c.stock),
        (5, "Attachments", c.attachments),
        (6, "Users, groups and companies", c.users),
        (7, "Upgrade log", lambda: c.log(hop_logs)),
        (8, "Apps installed", c.modules),
    ]
    out = []
    for n, name, run in steps:
        try:
            out.append(run())
        except RunError as exc:
            if exc.reason not in NOT_FINISHED:
                raise
            log.warning("check %d not finished: %s", n, exc.reason)
            out.append(check(n, name, None, NOT_FINISHED[exc.reason]))
    return [
        *out,
        check(9, "Every view renders", None, "not run in v1"),
        check(10, "Smoke flow", None, "not run in v1"),
    ]
