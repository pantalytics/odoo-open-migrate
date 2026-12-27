"""Quality check 13 after Enterprise went: a record of Enterprise's is one of an open app's now.

The app may have a model of the same name with ids of its own (`helpdesk.ticket`), so the same id
on both sides is not the same record. The load scripts write down which became which
(`kept.moved`; `became` in settled.json, in runs of ids). With that the two are compared like any
other record, and so is what points to one: a many2one, and the model and id on a message or a
file. A model nobody wrote that down for is not compared, and the check says so.
"""

import json
from collections import defaultdict

from .compare_enterprise import _in
from .compare_known import one_of, was_empty
from .compare_sql import few
from .compare_taxes import Taxes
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

# What the moves a rental's was split into have in common, and what they have together.
SAME = ["product_id", "sale_line_id", "picking_id", "state", "location_id", "location_dest_id"]
PARTS = ["quantity", "product_qty", "product_uom_qty", "packaging_uom_qty", "weight", "value"]

# What stays of a connection; the same list as `oom_enterprise.of_a_connection` in strip.sql.
CONNECTION = [
    "id",
    "name",
    "state",
    "active",
    "company_id",
    "currency_id",
    "account_online_link_id",
    "account_number",
    "balance",
    "provider_type",
    "last_sync",
    "last_refresh",
    "auto_sync",
    "expiring_synchronization_date",
    "create_date",
    "create_uid",
    "write_date",
    "write_uid",
]
BANK = ("account_online_link", "account_online_account")
TEXT = ("text", "varchar")
SHEET = "pan.fsm.worksheet"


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
        self._theirs: set[tuple[str, str]] | None = None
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
        self._activity_types()
        self.taxes = Taxes(cmp, values.ref.fields, values.work.fields)
        self.named["account_tax", "invoice_legal_notes"] = self.taxes.ids
        self._worksheets()
        self.named |= rentals(cmp, values.ref.columns)
        self.named |= keys_taken_out(cmp, values.ref.columns)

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
        if now and now[0] == SHEET and new == f"fsm.order,{self.orders.get(now[1])}":
            return True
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

    def _activity_types(self) -> None:
        """Enterprise's types of activity that a message is of are archived, not gone."""
        if self.cmp.both("mail_activity_type"):
            sql = (
                "SELECT d.res_id AS id FROM ir_model_data d WHERE d.model = 'mail.activity.type' "
                f"AND d.module IN ({_in(self.cmp.enterprise)})"
            )
            self.named["mail_activity_type", "active"] = self._ids("ref", sql)

    def _worksheets(self) -> None:
        """A file on a filled in worksheet is one of the work order that worksheet is on. The file
        of a question was called after its field, and is called after the question."""
        self.orders: dict[int, int] = {}
        old = [m for m, runs in self.became.items() if any(run[1] == SHEET for run in runs)]
        if not old or "pan_fsm_worksheet" not in self.cmp.tables("work"):
            return
        rows = self.cmp.q("work", "SELECT id, order_id FROM pan_fsm_worksheet")
        self.orders = {r["id"]: r["order_id"] for r in rows}
        sql = (
            f"SELECT t.id FROM ir_attachment t WHERE t.res_model IN ({_in(old)}) "
            "AND t.res_field IS NOT NULL"
        )
        self.named["ir_attachment", "name"] = self._ids("ref", sql)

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

    def theirs(self, field: dict) -> bool:
        """A field only Enterprise had: set aside, so in an open app or in the download."""
        if self._theirs is None:
            sql = (
                "SELECT f.model, f.name FROM ir_model_fields f JOIN ir_model_data d "
                "ON d.model = 'ir.model.fields' AND d.res_id = f.id GROUP BY f.model, f.name "
                f"HAVING bool_and(d.module IN ({_in(self.cmp.enterprise)}))"
            )
            self._theirs = {(r["model"], r["name"]) for r in self.cmp.q("ref", sql)}
        return (field["model"], field["field"]) in self._theirs

    def attention(self) -> list[dict]:
        items, had = [], self.values.lost_fields
        if went := [f for f in had if not f["own"] and self.theirs(f)]:
            names = sorted(f"{f['label']} ({f['field']} of {f['model']})" for f in went)
            items.append(
                {"what": f"{len(went)} fields that only Enterprise has",
                 "where": "the open app, or the download of what did not come along",
                 "stops": False, "detail": f"{few(names, 8)}."}
            )  # fmt: skip
        if own := [f for f in had if f["own"] and (f["model"], f["field"]) in self.fields]:
            names = [f"{f['label']} ({f['field']} of {f['model']})" for f in own]
            items.append(
                {"what": f"{len(own)} of your own fields that stood on an Enterprise app",
                 "where": "the download of what did not come along", "stops": False,
                 "detail": f"They have no place here, their values are kept: {few(names, 8)}."}
            )  # fmt: skip
        items += self.taxes.attention()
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


def _some(ids) -> str:
    return ", ".join(map(str, sorted(ids))) or "0"


def rentals(cmp, columns: dict[str, dict]) -> dict[tuple[str, str], set[int]]:
    """{(table, column): the ids it may differ on}. `columns`: the backup's, per table.

    A rental in Open Rental never makes a transfer, and has one serial number per pick-up. So three
    things differ on purpose, each named by id only when it adds up: a rented line counts what was
    picked up on the order, not by its moves; a move still to do for one is cancelled, and what it
    held is free again, that and no more; a done move of several serial numbers is one per number,
    together the same quantity and value.
    """
    if "is_rental" not in columns.get("sale_order_line", ()):
        return {}
    if "pan_rental_handover" not in cmp.tables("work"):
        return {}
    had = cmp.q("ref", "SELECT id, order_id FROM sale_order_line WHERE is_rental")
    now = cmp.q("work", "SELECT id, order_id FROM sale_order_line WHERE pan_is_rental")
    lines = {r["id"] for r in had} & {r["id"] for r in now}
    out = defaultdict(set)
    out["sale_order_line", "qty_delivered_method"] = lines
    if cmp.both("stock_move", "stock_move_line", "stock_quant"):
        _cancelled(cmp, columns, lines, out)
        _split(cmp, columns, out)
    return dict(out)


def _cancelled(cmp, columns, lines: set[int], out) -> None:
    todo = cmp.q(
        "ref",
        "SELECT id, picking_id, sale_line_id FROM stock_move "
        f"WHERE sale_line_id IN ({_some(lines)}) AND state NOT IN ('done', 'cancel')",
    )
    ids = _some(r["id"] for r in todo)
    sql = f"SELECT id FROM stock_move WHERE state = 'cancel' AND id IN ({ids})"
    done = {r["id"] for r in cmp.q("work", sql)}
    todo = [r for r in todo if r["id"] in done]
    if not todo:
        return
    for column in ("state", "quantity", "picked"):
        out["stock_move", column] |= done
    out["stock_picking", "state"] = {r["picking_id"] for r in todo if r["picking_id"]}
    ids = _some(r["sale_line_id"] for r in todo)
    orders = f"SELECT order_id AS id FROM sale_order_line WHERE id IN ({ids})"
    out["sale_order", "delivery_status"] = {r["id"] for r in cmp.q("ref", orders)}
    held = "quantity_product_uom"
    if held not in columns.get("stock_move_line", ()):
        held = "reserved_qty"  # 16.0
    rows = cmp.q(
        "ref",
        f"SELECT id, product_id, location_id, lot_id, {held} AS held FROM stock_move_line "
        f"WHERE move_id IN ({_some(done)})",
    )
    for column in ("state", "quantity", "quantity_product_uom", "picked"):
        out["stock_move_line", column] = {r["id"] for r in rows}
    freed = defaultdict(float)
    for r in rows:
        freed[r["product_id"], r["location_id"], r["lot_id"]] += float(r["held"] or 0)
    sql = (
        "SELECT id, product_id, location_id, lot_id, reserved_quantity AS held FROM stock_quant "
        f"WHERE product_id IN ({_some({key[0] for key in freed})})"
    )
    quants, less = defaultdict(set), defaultdict(float)
    for db, sign in (("ref", 1), ("work", -1)):
        for r in cmp.q(db, sql):
            key = (r["product_id"], r["location_id"], r["lot_id"])
            quants[key].add(r["id"])
            less[key] += sign * float(r["held"] or 0)
    for key, quantity in freed.items():
        if abs(quantity - less[key]) < 0.00001:
            out["stock_quant", "reserved_quantity"] |= quants[key]


def _split(cmp, columns, out) -> None:
    said = cmp.runner.settled(cmp.job_dir).get("expected", {}).get("made", {})
    made = {i for _why, ids in said.get("stock.move", []) for i in ids}
    if not made:
        return
    moved = f"SELECT id, move_id FROM stock_move_line WHERE move_id IN ({_some(made)})"
    to = {r["id"]: r["move_id"] for r in cmp.q("work", moved)}
    was = f"SELECT id, move_id FROM stock_move_line WHERE id IN ({_some(to)})"
    of = {r["id"]: r["move_id"] for r in cmp.q("ref", was)}
    parts = [c for c in PARTS if c in columns.get("stock_move", ())]
    names = ", ".join(["id", *SAME, *(f"coalesce({c}, 0)::float AS {c}" for c in parts)])
    sql = "SELECT {} FROM stock_move WHERE id IN ({})"
    before = {r["id"]: r for r in cmp.q("ref", sql.format(names, _some(of.values())))}
    after = cmp.q("work", sql.format(names, _some({*of.values(), *made})))
    after = {r["id"]: r for r in after}
    for move, old in before.items():
        lines = {line for line, first in of.items() if first == move}
        group = [after[i] for i in {move, *(to[line] for line in lines)} if i in after]
        same = all(r[c] == old[c] for r in group for c in SAME)
        if same and all(abs(sum(r[c] for r in group) - old[c]) < 0.00001 for c in parts):
            out["stock_move_line", "move_id"] |= lines
            for c in parts:
                out["stock_move", c].add(move)


def keys_taken_out(cmp, columns: dict[str, dict]) -> dict[tuple[str, str], set[int]]:
    """{("mail_message", column): ids}: a message about a bank account that quoted a key to the
    bank. strip.sql wrote *** over it. Only when the text is what it was with exactly the keys
    taken out: one that lost anything else still differs. No key is read out of the database."""
    keys = [
        f'SELECT t."{name}" AS value FROM {table} t WHERE length(t."{name}") >= 8'
        for table in BANK
        for name, kind in sorted(columns.get(table, {}).items())
        if name not in CONNECTION and kind in TEXT
    ]
    if not keys or not cmp.both("mail_message"):
        return {}
    out = {}
    for column in ("body", "subject"):
        if column not in columns.get("mail_message", {}):
            continue
        found = cmp.q(
            "ref",
            "WITH RECURSIVE keys AS (SELECT row_number() OVER () AS n, value FROM "
            f"({' UNION '.join(keys)}) k), texts AS (SELECT m.id, 0::bigint AS n, "
            f"m.{column}::text AS value FROM mail_message m WHERE m.model = 'account.journal' "
            f"AND EXISTS (SELECT 1 FROM keys k WHERE position(k.value IN m.{column}) > 0) "
            "UNION ALL SELECT t.id, k.n, replace(t.value, k.value, '***') "
            "FROM texts t JOIN keys k ON k.n = t.n + 1) "
            "SELECT t.id, md5(t.value) AS now FROM texts t "
            "WHERE t.n = (SELECT count(*) FROM keys)",
        )
        if not found:
            continue
        ids = ", ".join(str(int(r["id"])) for r in found)
        sql = f"SELECT m.id, md5(m.{column}) AS now FROM mail_message m WHERE m.id IN ({ids})"
        now = {r["id"]: r["now"] for r in cmp.q("work", sql)}
        out["mail_message", column] = {r["id"] for r in found if now.get(r["id"]) == r["now"]}
    return out
