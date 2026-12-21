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
hold at least the records of both. Every other difference fails the check.
"""

import re
from pathlib import Path

from .recipe import Recipe
from .runner import logtail

BIG = 1_000_000
CHUNK = 60
BUCKET = 5000
SHOW = 8

# Rows the upgrade itself writes or rewrites, not data a customer entered.
TECHNICAL = {
    "ir.attachment",  # check 5
    "ir.config_parameter",  # versions and neutralizing write keys
    "ir.cron.trigger",
    "ir.default",  # modules set defaults from code
    "ir.logging",
    "ir.model.constraint",
    "ir.model.data",  # the xml ids themselves
    "ir.model.fields",
    "ir.model.fields.selection",
    "ir.model.relation",
    "ir.module.module.dependency",
    "ir.profile",
    "bus.bus",
    "bus.presence",
    "mail.tracking.value",  # follows its mail.message, which is counted
    "res.users.apikeys",
    "res.users.log",
}

# Models that a hop renames or merges into another, from OCA/OpenUpgrade's
# upgrade_analysis.txt at the commits in data/*.json ("obsolete model X
# (renamed to Y)" and "(merged to Y)", transient and abstract left out),
# plus the merges done by its migration scripts (marked).
MOVES = {
    # 16.0 to 17.0
    "hr.leave.stress.day": "hr.leave.mandatory.day",
    "mail.channel": "discuss.channel",
    "mail.channel.member": "discuss.channel.member",
    "mail.channel.rtc.session": "discuss.channel.rtc.session",
    "mailing.contact.subscription": "mailing.subscription",
    "payment.icon": "payment.method",
    "restaurant.printer": "pos.printer",
    "repair.line": "stock.move",
    # 17.0 to 18.0
    "google.calendar.credentials": "res.users.settings",
    "hr.applicant.skill": "hr.candidate.skill",
    "l10n_es_edi_facturae_adm_centers.ac_role_type": "l10n_es_edi_facturae.ac_role_type",
    "l10n_es_edi_facturae.certificate": "certificate.certificate",
    "l10n_es_edi.certificate": "certificate.certificate",
    "l10n_es_edi_verifactu.certificate": "certificate.certificate",
    "mail.notification.web.push": "mail.push",
    "mail.partner.device": "mail.push.device",
    "mail.shortcode": "mail.canned.response",
    "microsoft.calendar.credentials": "res.users.settings",
    "mrp.document": "product.document",
    "pos.combo": "product.combo",
    "pos.combo.line": "product.combo.item",
    # 18.0 to 19.0
    "hr.contract": "hr.version",
    "hr.attendance.overtime": "hr.attendance.overtime.line",
    "hr.candidate": "hr.applicant",
    "web_editor.converter.test": "html_editor.converter.test",
    "web_editor.converter.test.sub": "html_editor.converter.test.sub",
    "product.packaging": "product.uom",
    "procurement.group": "stock.reference",
    "stock.package_level": "stock.package.history",
    "stock.quant.package": "stock.package",
    "stock.valuation.layer": "product.value",
    "hr.candidate.skill": "hr.applicant.skill",
    "sale.order.option": "sale.order.line",  # script: sale_management post-migration
    "sale.order.template.option": "sale.order.template.line",  # script, as above
}

_MODEL = re.compile(r"^[a-z0-9_.]+$")


def _owned(model: str, alias: str = "t") -> str:
    """SQL: the row `alias` of `model` has an xml id of an installed module."""
    return (
        "EXISTS (SELECT 1 FROM ir_model_data d JOIN ir_module_module mm ON mm.name = d.module "
        f"WHERE d.model = {model} AND d.res_id = {alias}.id)"
    )


def _parent_owned(column: str, alias: str = "t") -> str:
    """SQL: the record the row `alias` is attached to has an xml id of an installed module."""
    return (
        "EXISTS (SELECT 1 FROM ir_model_data p JOIN ir_module_module pm ON pm.name = p.module "
        f"WHERE p.model = {alias}.{column} AND p.res_id = {alias}.res_id)"
    )


# The customer's files: stored, not a generated asset (those have a url), on no record of a module.
ATTACHMENTS = (
    "t.type = 'binary' AND t.url IS NULL AND coalesce(t.res_model, '') <> 'ir.ui.view' "
    f"AND NOT {_owned(repr('ir.attachment'))} AND NOT {_parent_owned('res_model')}"
)


def check(n: int, name: str, ok: bool | None, detail: str) -> dict:
    return {"n": n, "name": name, "ok": ok, "detail": detail}


def _few(items, show: int = SHOW) -> str:
    items = list(items)
    more = f" and {len(items) - show} more" if len(items) > show else ""
    return ", ".join(str(i) for i in items[:show]) + more


class Compare:
    def __init__(self, runner, job_dir: Path):
        self.runner, self.job_dir = runner, Path(job_dir)
        self._tables: dict[str, set[str]] = {}
        self._attached: dict[str, dict[str, str]] = {}
        self._models: dict[str, set[str]] = {}

    def q(self, db: str, sql: str, limit: int = BIG) -> list[dict]:
        return self.runner.query(self.job_dir, db, sql, limit)

    def tables(self, db: str) -> set[str]:
        if db not in self._tables:
            rows = self.q(
                db,
                "SELECT c.relname AS t FROM pg_class c "
                "JOIN pg_namespace s ON s.oid = c.relnamespace "
                "WHERE s.nspname = 'public' AND c.relkind = 'r'",
            )
            self._tables[db] = {r["t"] for r in rows}
        return self._tables[db]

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

    def counts(self, db: str, models: list[str]) -> dict[str, int]:
        """The customer's records per model (see the module's docstring)."""
        out: dict[str, int] = {}
        attached = self.attached(db)
        for i in range(0, len(models), CHUNK):
            parts = []
            for m in models[i : i + CHUNK]:
                table = m.replace(".", "_")
                where = f"NOT {_owned(repr(m))}"
                if table in attached:
                    where += f" AND NOT {_parent_owned(attached[table])}"
                parts.append(
                    f"SELECT '{m}' AS model, count(*) AS n FROM \"{table}\" t WHERE {where}"
                )
            out.update({r["model"]: r["n"] for r in self.q(db, " UNION ALL ".join(parts))})
        return out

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
            if sources and b[m] >= a[m] + sum(gone[s] for s in sources):
                explained.append(f"{line} (from {', '.join(sources)})")
            else:
                bad.append(line)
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
            "round(sum(l.amount_residual), 2)::text AS residual "
            "FROM account_move_line l JOIN account_account a ON a.id = l.account_id "
            "WHERE l.parent_state = 'posted' "
            "AND a.account_type IN ('asset_receivable', 'liability_payable') "
            "GROUP BY 1, 2, 3 HAVING round(sum(l.amount_residual), 2) <> 0"
        )
        key = ("company_id", "partner_id", "account_type")
        models = ("account.move.line", "account.account")
        return self._same(3, "Open receivables and payables", models, sql, key, "open balances")

    def stock(self) -> dict:
        sql = (
            "SELECT product_id, location_id, round(sum(quantity), 4)::text AS qty "
            "FROM stock_quant GROUP BY 1, 2 HAVING round(sum(quantity), 4) <> 0"
        )
        result = self._same(
            4, "Stock", ("stock.quant",), sql, ("product_id", "location_id"), "quantities"
        )
        if not self.present("stock.quant"):
            return result
        layer = "stock_valuation_layer"
        if self.present("stock.valuation.layer"):
            value = self._same(
                4,
                "Stock",
                ("stock.valuation.layer",),
                f"SELECT company_id, product_id, round(sum(value), 2)::text AS value "
                f"FROM {layer} GROUP BY 1, 2",
                ("company_id", "product_id"),
                "product values",
            )
            result["ok"] = result["ok"] and value["ok"]
            result["detail"] += f"; value: {value['detail']}"
        elif "stock.valuation.layer" in self.models("ref"):
            result["detail"] += "; value not compared: stock.valuation.layer is not in the target"
        return result

    # -- 5 --------------------------------------------------------------------------

    def attachments(self) -> dict:
        if not self.both("ir_attachment"):
            return check(5, "Attachments", False, "ir_attachment is missing")
        buckets = (
            f"SELECT id / {BUCKET} AS b, count(*) AS n, "
            "md5(string_agg(id::text || ':' || coalesce(checksum, ''), ',' ORDER BY id)) AS h "
            f"FROM ir_attachment t WHERE {ATTACHMENTS} GROUP BY 1"
        )
        a, b = self.keyed("ref", buckets, ("b",)), self.keyed("work", buckets, ("b",))
        total = sum(r["n"] for r in a.values())
        missing, changed = [], []
        for key, row in sorted(a.items()):
            if b.get(key, {}).get("h") == row["h"]:
                continue
            rows = (
                f"SELECT id, coalesce(checksum, '') AS c FROM ir_attachment t "
                f"WHERE {ATTACHMENTS} AND id / {BUCKET} = {int(key[0])}"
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
        detail += "; files on disk are not opened in v1"
        return check(5, "Attachments", not (missing or changed), detail)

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
        errors, warnings, missing = [], 0, []
        for path in hop_logs:
            path = Path(path)
            if not path.exists():
                missing.append(path.name)
                continue
            text = path.read_text(errors="replace")
            errors += [(path.stem, line) for line in logtail.error_lines(text)]
            warnings += len(logtail.warning_lines(text))
        detail = f"{len(errors)} error lines, {warnings} warnings in {len(hop_logs)} hop logs"
        if missing:
            detail += f"; no log for {_few(missing)}"
        if errors:
            shown = [f"{hop}: {logtail.redact(line)[:200]}" for hop, line in errors[:3]]
            detail += "; first: " + " | ".join(shown)
        return check(7, "Upgrade log", not errors and not missing and bool(hop_logs), detail)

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
        for name in sorted(ref - dropped):
            name = renamed.get(name, name)
            state = work.get(name)
            if state is None:
                gone.append(name)
            elif state != "installed":
                lost.append(f"{name} ({state})")
        installed = sum(1 for s in work.values() if s == "installed")
        detail = f"{installed} modules installed"
        if pending:
            detail += f"; pending: {_few(pending)}"
        if lost:
            detail += f"; no longer installed: {_few(lost)}"
        if gone:
            detail += f"; renamed or merged by the hop: {_few(gone)}"
        if dropped:
            detail += f"; left out by the recipe: {_few(sorted(dropped))}"
        return check(8, "Modules installed", not (pending or lost), detail)


def quality(runner, job_dir: Path, hop_logs: list[Path]) -> list[dict]:
    """Checks 1 to 10 of docs/plan.md section 5, in order."""
    c = Compare(runner, job_dir)
    return [
        c.records(),
        c.trial_balance(),
        c.open_items(),
        c.stock(),
        c.attachments(),
        c.users(),
        c.log(hop_logs),
        c.modules(),
        check(9, "Every view renders", None, "not run in v1"),
        check(10, "Smoke flow", None, "not run in v1"),
    ]
