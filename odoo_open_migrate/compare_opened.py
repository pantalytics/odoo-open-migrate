"""Quality check 13 after Enterprise went: a record of Enterprise's is one of an open app's now.

The app may have a model of the same name with ids of its own (`helpdesk.ticket`), so the same id
on both sides is not the same record. The load scripts write down which became which
(`kept.moved`; `became` in settled.json, in runs of ids). With that the two are compared like any
other record, and so is what points to one: a many2one, and the model and id on a message or a
file. A model nobody wrote that down for is not compared, and the check says so.
"""

import json

from .compare_enterprise import _in
from .compare_known import one_of, was_empty
from .compare_rentals import named as rentals
from .compare_sql import few
from .compare_types import text_sql

# Columns that together say which record a row is about.
ABOUT = (("model", "res_id"), ("res_model", "res_id"), ("parent_res_model", "parent_res_id"))
MAX_RUNS = 1_500  # of ids in one statement
PARKED = "oom:"  # the model of what did not come along, until it is in the export
# The same said in the open app's words.
WORDS = {
    ("account_asset", "method_period"): one_of({"1": "month", "12": "year"}),
    ("account_asset_group", "company_id"): was_empty,
    ("helpdesk_ticket", "kanban_state"): was_empty,
}
# A payment not posted yet, with a way to pay that only Enterprise has: strip_records.py gave it
# the manual one of its journal.
PAYMENTS = ("payment_method_line_id", "payment_method_id", "outstanding_account_id")


class Opened:
    def __init__(self, cmp, values):
        self.cmp, self.values = cmp, values
        said = cmp.runner.settled(cmp.job_dir)
        self.became = said.get("became", {})
        self.models = cmp.one_side("ref")
        self.selections: dict[tuple, set[str]] = {}
        for s in said.get("selections", []):
            key = (s["model"].replace(".", "_"), s["field"])
            self.selections.setdefault(key, set()).add(str(s["value"]))
        # The customer's fields that stood on Enterprise's; they went to the download.
        self.fields = {(f["model"], f["field"]) for f in said.get("custom_fields", [])}
        self.not_compared: list[str] = []
        self.payments = 0  # drafts that got another way to pay
        # What is named elsewhere, by id: a customer's view that was cut to what is left.
        views = {v["id"] for v in said.get("views", [])}
        self.named = {("ir_ui_view", c): views for c in ("arch_db", "arch_prev", "active")}
        self._payments()
        self._contracts()
        self._files()
        self._reports()
        self._bank_fees()
        self._campaigns()
        self._approvals()
        self.named |= rentals(cmp, values.ref.columns)

    def now(self, model: str, old: int) -> tuple[str, int] | None:
        for first, there, new, n in self.became.get(model, ()):
            if first <= old < first + n:
                return there, new + old - first
        return None

    def rows(self, model: str, now: str, table: str, columns) -> str | None:
        """SQL: the rows of the app's `table` under the id each had in the backup."""
        runs = [(old, new, n) for old, there, new, n in self.became.get(model, ()) if there == now]
        if not runs or len(runs) > MAX_RUNS:
            self.not_compared.append(model)
            return None
        ids = ", ".join(f"({old}, {new}, {n})" for old, new, n in runs)
        rest = ", ".join(f't."{c}"' for c in columns if c != "id")
        return (
            f"(SELECT r.old + g.i AS id, {rest} FROM (VALUES {ids}) r(old, new, n) "
            "CROSS JOIN LATERAL generate_series(0, r.n - 1) AS g(i) "
            f'JOIN "{table}" t ON t.id = r.new + g.i)'
        )

    def _add(self, key: tuple[str, str], rule) -> None:
        allow = self.values.known.allow
        first = allow.get(key)
        allow[key] = rule if first is None else lambda a, b: first(a, b) or rule(a, b)

    def rules(self, table: str, model: str, columns) -> None:
        """What may differ in `table` because Enterprise went."""
        fields = self.values.ref.fields[model]
        for column in columns:
            to = fields.get(column, {}).get("relation")
            if fields.get(column, {}).get("ttype") == "many2one" and to in self.models:
                self._add((table, column), lambda a, b, to=to: self._link(to, a, b))
            if rule := WORDS.get((table, column)):
                self._add((table, column), rule)
            if gone := self.selections.get((table, column)):
                self._add((table, column), lambda a, _b, gone=gone: a in gone)
        for named, record in ABOUT:
            if named in columns and record in columns:
                self._add((table, named), self._model)
                self._add((table, record), self._about)
                kind = self.values.ref.columns[table][named]
                before = text_sql(named, kind, kind, self.values.moves)
                self.values.known.sql[table, record] = (
                    f"concat({before}, ',', t.\"{record}\")",
                    f'concat(t."{named}", \',\', t."{record}")',
                )

    def _link(self, to: str, old: str, new: str) -> bool:
        if to not in self.became:
            return True
        now = self.now(to, int(old)) if old.isdigit() else None
        return bool(now) and new == str(now[1])

    def _model(self, old: str, new: str) -> bool:
        if old not in self.models:
            return False
        there = {run[1] for run in self.became.get(old, ())}
        return new in there or new == PARKED + old or self._taken_in(new)

    def _taken_in(self, model: str) -> bool:
        """An open app's: the file of a payslip that was in Documents too is there now."""
        return model in self.cmp.one_side("work")

    def _about(self, old: str, new: str) -> bool:
        model, _, record = old.rpartition(",")
        if model not in self.models:
            return False
        now = self.now(model, int(record)) if record.isdigit() else None
        if not now and self._taken_in(new.rpartition(",")[0]):
            return True
        return new == ("{},{}".format(*now) if now else f"{PARKED}{model},{record}")

    def _ids(self, db: str, sql: str) -> set[int]:
        return {r["id"] for r in self.cmp.q(db, sql)}

    def _contracts(self) -> None:
        """What a contract of the open app invoices now is no longer invoiced from its order."""
        if "contract_line" not in self.cmp.tables("work") or not self.cmp.both("sale_order_line"):
            return
        now = "FROM sale_order_line t JOIN contract_line c ON c.sale_order_line_id = t.id"
        lines = self._ids("work", f"SELECT DISTINCT t.id {now}")
        for column in ("invoice_status", "qty_to_invoice", "untaxed_amount_to_invoice"):
            self.named["sale_order_line", column] = lines
        orders = self._ids("work", f"SELECT DISTINCT t.order_id AS id {now}")
        self.named["sale_order", "invoice_status"] = orders

    def _files(self) -> None:
        """The file of a document is the content of a record in the open app: a field's now."""
        if self.models and self.cmp.both("ir_attachment"):
            sql = f"SELECT t.id FROM ir_attachment t WHERE t.res_model IN ({_in(self.models)})"
            self.named["ir_attachment", "res_field"] = self._ids("ref", sql)

    def _reports(self) -> None:
        """A report that was a country's version of one of Enterprise's: that one went."""
        if self.cmp.both("account_report"):
            roots = (
                "SELECT d.res_id FROM ir_model_data d WHERE d.model = 'account.report' "
                f"AND d.module IN ({_in(self.cmp.enterprise)})"
            )
            sql = f"SELECT t.id FROM account_report t WHERE t.root_report_id IN ({roots})"
            self.named["account_report", "root_report_id"] = self._ids("ref", sql)

    def _bank_fees(self) -> None:
        """The button for bank fees stood on the chart's first cost account, wages in the
        Netherlands: Open Accounting puts it on bank charges. Not where a person set it up."""
        if self.cmp.both("account_reconcile_model", "account_reconcile_model_line"):
            sql = (
                "SELECT t.id FROM account_reconcile_model_line t JOIN ir_model_data d "
                "ON d.model = 'account.reconcile.model' AND d.res_id = t.model_id "
                "WHERE d.module = 'account' AND d.name LIKE '%\\_bank\\_fees\\_reco' "
                "AND coalesce(t.write_uid, 1) = 1"
            )
            named = self._ids("ref", sql)
            self.named["account_reconcile_model_line", "account_id"] = named

    def _campaigns(self) -> None:
        """The mail of an activity is the campaign's now: a draft for Email Marketing, for nobody
        by itself. Two activities that shared one have one each, with what theirs sent."""
        flag, link = "use_in_marketing_automation", "marketing_trace_id"
        if "automation_record_step" not in self.cmp.tables("work"):
            return
        columns = self.values.ref.columns
        if flag in columns.get("mailing_mailing", ()):
            had = self._ids("ref", f"SELECT t.id FROM mailing_mailing t WHERE t.{flag}")
            drafts = "SELECT t.id FROM mailing_mailing t WHERE t.state = 'draft'"
            now = self._ids("work", drafts)
            self.named["mailing_mailing", "state"] = had & now
            ours = self._ids("work", f"{drafts} AND t.pan_automation_step_id IS NOT NULL")
            self.named["mailing_mailing", "mailing_domain"] = had & ours
        if link in columns.get("mailing_trace", ()):
            had = self._ids("ref", f"SELECT t.id FROM mailing_trace t WHERE t.{link} IS NOT NULL")
            now = (
                "FROM mailing_trace t JOIN automation_record_step r ON r.id = t.pan_record_step_id "
                "JOIN automation_configuration_step s ON s.id = r.configuration_step_id "
                "AND s.pan_mailing_id = t.mass_mailing_id"
            )
            self.named["mailing_trace", "mass_mailing_id"] = had & self._ids(
                "work", f"SELECT t.id {now}"
            )
            self.named["link_tracker_click", "mass_mailing_id"] = self._ids(
                "work",
                f"SELECT c.id {now} JOIN link_tracker_click c ON c.mailing_trace_id = t.id "
                "AND c.mass_mailing_id = t.mass_mailing_id",
            )

    def _approvals(self) -> None:
        """Who has to approve a request keeps the activity that asks it, with the open app's type
        of activity and as one that the app closes itself."""
        if "approval.request" in self.became and self.cmp.both("mail_activity"):
            sql = "SELECT t.id FROM mail_activity t WHERE t.res_model = 'approval.request'"
            for column in ("activity_type_id", "automated"):
                self.named["mail_activity", column] = self._ids("ref", sql)

    def _payments(self) -> None:
        lines = "account_payment_method_line"
        if not self.cmp.both("account_payment", lines):
            return
        methods = (
            "SELECT d.res_id FROM ir_model_data d WHERE d.model = 'account.payment.method' "
            f"AND d.module IN ({_in(self.cmp.enterprise)})"
        )
        gone = self._ids("ref", f"SELECT id FROM {lines} WHERE payment_method_id IN ({methods})")
        if not gone:
            return
        some = ", ".join(map(str, sorted(gone)))
        state = "coalesce(to_jsonb(t) ->> 'state', (SELECT m.state FROM account_move m "
        drafts = self._ids(
            "ref",
            f"SELECT t.id FROM account_payment t WHERE t.payment_method_line_id IN ({some}) "
            f"AND {state}WHERE m.id = t.move_id)) = 'draft'",
        )
        self.payments = len(drafts)
        self.named |= {("account_payment", c): drafts for c in PAYMENTS}
        self.named[lines, "journal_id"] = gone
        for way in ("inbound", "outbound"):
            column = ("res_partner", f"property_{way}_payment_method_line_id")
            self._add(column, lambda old, new: not new and _all_in(old, gone))

    def attention(self) -> list[dict]:
        items, had = [], self.values.lost_fields
        if own := [f for f in had if f["own"] and (f["model"], f["field"]) in self.fields]:
            names = [f"{f['label']} ({f['field']} of {f['model']})" for f in own]
            items.append(
                {"what": f"{len(own)} of your own fields that stood on an Enterprise app",
                 "where": "the download of what did not come along", "stops": False,
                 "detail": f"They cannot be in Community, their values are kept: {few(names, 8)}."}
            )  # fmt: skip
        if not self.payments:
            return items
        return [
            *items,
            {"what": f"{self.payments} draft payments have another way to pay", "stops": False,
             "where": "Accounting, Payments, filter on Draft",
             "detail": "Theirs was one that only Enterprise has. They are set to the manual one."}
        ]  # fmt: skip


def _all_in(old: str, gone: set[int]) -> bool:
    """The value of each company in `{"1": 5}` is one of `gone`."""
    try:
        said = json.loads(old)
    except ValueError:
        return False
    return isinstance(said, dict) and all(v in gone for v in said.values() if v)
