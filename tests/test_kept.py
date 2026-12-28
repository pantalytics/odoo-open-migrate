"""kept.py, the start of every load script: what it refuses, and which files it saves.

It runs inside `odoo shell`; here `env` is a small stand-in.
"""

import re
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

import odoo_open_migrate.community as community
from odoo_open_migrate.community import plan

HERE = Path(community.__file__).parent


class Cursor:
    def __init__(self, rows=()):
        self.rows, self.said = list(rows), []

    def execute(self, sql, params=()):
        self.said.append(sql)

    def fetchall(self):
        return self.rows if "FROM dms_file" in self.said[-1] else []


class Env(dict):
    cr = None

    def flush_all(self):
        pass


def kept(cr=None, **models):
    env = Env({name.replace("__", "."): model for name, model in models.items()})
    env.cr = cr or Cursor()
    names = {"env": env}
    exec((HERE / "kept.py").read_text(), names)  # as the runner does
    return names["kept"]


class Files:
    """`dms.file` with our app on it, writing down what it is asked."""

    pan_url = None

    def __init__(self):
        self.adopted = []

    def browse(self, i):
        self.now = i
        return self

    def _pan_adopt_attachment(self, attachment, from_models=()):
        self.adopted.append((self.now, attachment, from_models))


def test_an_open_app_without_what_the_load_uses_is_a_named_stop():
    k = kept(dms__file=Files())
    k.needs("pan_documents", {"dms.file": "pan_url _pan_adopt_attachment"})
    with pytest.raises(RuntimeError, match=r"^open_app_does_not_fit: .*dms\.file\._pan_adopt_new,"):
        k.needs("pan_documents", {"dms.file": "_pan_adopt_new", "dms.tag": "pan_role"})


class Columns(Cursor):
    """A kept table: {column: how many rows have it filled in}."""

    def execute(self, sql, params=()):
        self.said.append(sql)
        self.asked = params

    def fetchall(self):
        if "information_schema" in self.said[-1]:
            return [(name,) for name in self.rows[0]]
        return (
            [("planning_role", "e_planning_role", "table")] if "kind FROM" in self.said[-1] else []
        )

    def fetchone(self):
        return (self.rows[0][self.asked[0]],)


def test_a_filled_in_column_without_a_place_is_named():
    k = kept(Columns([{"id": 4, "name": 4, "sync_shift_rental": 2, "x_empty": 0}]))
    k.unplaced("planning_role", ["id", "name"], "Planning: a role")
    k.unplaced("not_in_the_backup", [], "Nothing")
    assert k.notes == [
        "Planning: a role has no place here for its field sync_shift_rental (2 filled in)."
    ]


CORE = re.compile(  # Community's own models, as far as the load scripts use them
    r"(delivery|hr|ir|mail|mailing|mrp|product|project|purchase|rating|res|resource|sale|sms|stock|uom|utm)\..*"
    r"|helpdesk\.ticket\.stage"  # the OCA's, under Open Helpdesk
    r"|account\.(account|payment|payment\.method\.line|bank\.statement\.line|journal|move|move\.line|tax|fiscal\.position|analytic\.line)"
)
# Values of a selection, and what is only there beside another app.
NOT_OURS = {"pan_changed", "pan_refused", "pan_saved", "pan_point_ids"}
NOT_OURS |= {f"pan_{n}" for n in ("initial", "radio", "selection", "stamp", "strikethrough")}
NOT_OURS |= {"pan_textarea", "pan_use_coupons", "pan_use_refunds", "pan_use_repairs"}
NOT_OURS |= {"pan_use_returns", "pan_ticket_id", "pan_sms_template_id", "pan_employee_ratio"}
NOT_OURS |= {"pan_planning_shift"}  # a table, only touched when it is there
NOT_OURS |= {"pan_loan_sync_later", "pan_loan_undo", "pan_free_names"}  # keys of the context
NOT_OURS |= {"pan_appointment_import", "pan_worksheet_import"}
MODULES = {f"pan_{n}" for n in ("accounting", "documents", "field_service", "helpdesk", "sign")}
MODULES |= {
    "pan_accounting_bank_sync",
    "pan_accounting_deferral",
    "pan_accounting_fiscal_category",
    "pan_accounting_loan",
    "pan_accounting_transfer",
    "pan_approvals",
    "pan_approvals_purchase",
    "pan_appointments",
    "pan_barcode",
    "pan_dashboards",
    "pan_field_service_worksheet",
    "pan_marketing_automation",
    "pan_planning",
    "pan_planning_project",
    "pan_planning_sale",
    "pan_plm",
    "pan_quality",
    "pan_rental",
    "pan_rental_stock",
    "pan_timesheets",
    "pan_timesheets_sale",
    "pan_shop_floor",
    "pan_shop_floor_cost",
    "pan_website_rental",
    *plan.LOADS.values(),
}


@pytest.mark.parametrize("name", plan.LOADS)
def test_every_load_checks_the_open_app_before_anything_is_written(name):
    """What it uses of ours is named in needs.json, and looked at first."""
    text = (HERE / "loads" / f"{name}.py").read_text()
    needs = plan.needs()[name]
    script = plan.load_script(name)
    assert script.startswith(f"kept.needs({plan.LOADS[name]!r}, {{") and text in script
    ran = {}
    exec(script.split("\n")[0], {"kept": SimpleNamespace(needs=lambda *a: ran.update(a=a))})
    assert ran["a"] == (plan.LOADS[name], needs)
    models = set(re.findall(r'env\["([a-z_.]+)"\]', text))
    unknown = {m for m in models - set(needs) if not CORE.fullmatch(m)}
    assert not unknown
    module = re.escape(plan.LOADS[name].replace("_", "."))
    ours = set(re.findall(r"\b_?pan_\w+", re.sub(rf"\b(pan_documents\w*|{module}\S*)", "", text)))
    named = set(" ".join(needs.values()).split())
    named |= {model.replace(".", "_") for model in needs}  # its table, in SQL
    assert not {n for n in ours if n.lstrip("_") not in MODULES} - named - NOT_OURS


def test_what_a_loaded_file_shows_is_saved_before_the_clean_up():
    files = Files()
    k = kept(Cursor([(7, 70, "oom:hr.payslip"), (8, 80, "oom:x")]), dms__file=files)
    k.adopt_files()
    assert files.adopted == [(7, 70, ("oom:hr.payslip",)), (8, 80, ("oom:x",))]
    kept().adopt_files()  # no Documents here: nothing to save

    settle = (HERE / "settle.py").read_text()
    assert settle.index("kept.adopt_files()") < settle.index("def export_files")


class Moved(Cursor):
    """Says where the records of `ids` ({(old model, old id): (new model, new id)}) are."""

    def __init__(self, tables, ids):
        super().__init__(tables)
        self.ids = ids

    def execute(self, sql, params=()):
        super().execute(sql, params)
        self.asked = params

    def fetchall(self):
        if ".tables" in self.said[-1]:
            return self.rows
        model, wanted = self.asked
        return [(i, *self.ids[model, i]) for i in wanted if (model, i) in self.ids]


def test_a_link_to_a_moved_record_points_to_where_it_is_now():
    """`account.asset` is a model of Enterprise and of OCA, with other ids: number 5 of the
    backup is 9 here, and the 5 that is here is another one."""

    class Here:
        def sudo(self):
            return self

        def browse(self, ids):
            self.ids = [i for i in ids if i == 5]
            return self

        def exists(self):
            return self

    cr = Moved(
        [("account_asset", "e_account_asset", "table")],
        {("account.asset", 5): ("account.asset", 9)},
    )
    k = kept(cr, account__asset=Here(), res__partner=Here())
    refs = [("account.asset", 5), ("account.asset", 6), ("res.partner", 5), ("res.partner", 6)]
    assert k.now([*refs, ("gone.model", 1), (None, 1), ("res.partner", False)]) == {
        ("account.asset", 5): ("account.asset", 9),
        ("res.partner", 5): ("res.partner", 5),
    }


def test_a_load_that_links_to_moved_records_comes_after_the_ones_that_move_them():
    order = list(plan.LOADS)
    for moves in ("accounting", "helpdesk", "sign", "knowledge", "approvals"):
        assert order.index("documents") > order.index(moves)
    for later in ("sign", "field_service"):
        assert order.index(later) > order.index("helpdesk")


def test_a_value_per_company_of_17_reads_as_a_column_of_18():
    k = kept()
    row = {"company_id": 1, "value_text": None, "value_reference": None, "value_datetime": None}
    row |= {"res_id": "res.partner,7"}
    k.rows = lambda table: [
        {**row, "id": 1, "type": "selection", "value_text": "manual", "field_name": "kind"},
        {**row, "id": 2, "type": "many2one", "value_reference": "res.users,8", "field_name": "who"},
        {**row, "id": 3, "type": "date", "value_datetime": datetime(2026, 1, 2), "field_name": "d"},
        {**row, "id": 4, "type": "char", "value_text": "x", "field_name": "not asked"},
        {**row, "id": 5, "type": "selection", "res_id": None, "field_name": "kind"},
    ]
    assert k.properties("res.partner", ("kind", "who", "d")) == {
        7: {"kind": {"1": "manual"}, "who": {"1": 8}, "d": {"1": date(2026, 1, 2)}}
    }
    assert k.counts == {"ir_property": 3}
