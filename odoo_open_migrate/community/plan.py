"""What the open apps step installs, from where, and which load scripts run after it."""

import json
from dataclasses import dataclass
from pathlib import Path

from . import coverage

HERE = Path(__file__).parent
# {load script: the open module it fills}, in the order they run: a script may point to
# what an earlier one made (a job to its ticket, a file to the request it was signed in).
LOADS = {
    "accounting": "pan_accounting",
    "asset_changes": "pan_accounting_asset_change",
    "payments": "pan_accounting",
    "direct_debit": "pan_accounting_direct_debit",
    "budgets": "pan_accounting_budget_analytic",
    "report_budgets": "pan_accounting_budget_financial",
    "three_way": "pan_accounting_three_way_match",
    "intrastat": "pan_accounting_intrastat",
    "loans": "pan_accounting_loan",
    "deferrals": "pan_accounting_deferral",
    "transfers": "pan_accounting_transfer",
    "fiscal_categories": "pan_accounting_fiscal_category",
    "bank_sync": "pan_accounting_bank_sync",
    "subscriptions": "product_contract",
    "helpdesk": "pan_helpdesk",
    "helpdesk_more": "pan_helpdesk",
    "field_service": "pan_field_service",
    "sign": "pan_sign",
    "sign_more": "pan_sign",
    "knowledge": "document_page",
    "planning": "pan_planning",
    "planning_project": "pan_planning_project",
    "planning_sale": "pan_planning_sale",
    "planning_repeats": "pan_planning",
    "project_timeline": "pan_project_timeline",
    "barcode": "pan_barcode",
    "approvals": "pan_approvals",
    "approvals_purchase": "pan_approvals_purchase",
    "rental": "pan_rental",
    "rental_orders": "pan_rental",
    "rental_stock": "pan_rental_stock",
    "rental_website": "pan_website_rental",
    "quality_sheets": "pan_quality",
    "quality": "pan_quality",
    "quality_checks": "pan_quality",
    "quality_answers": "pan_quality",
    "shop_floor": "pan_shop_floor",
    "shop_floor_cost": "pan_shop_floor_cost",
    "maintenance": "pan_mrp_maintenance",
    "plm": "pan_plm",
    "plm_changes": "pan_plm",
    "documents": "pan_documents",
    "documents_more": "pan_documents",
    "dashboards": "pan_dashboards",
    "dashboards_gone": "pan_dashboards",
    "appointments": "pan_appointments",
    "appointment_bookings": "pan_appointments",
    "timesheets": "pan_timesheets",
    "timesheets_sale": "pan_timesheets_sale",
    "worksheets": "pan_field_service_worksheet",
    "marketing": "pan_marketing_automation",
    "marketing_people": "pan_marketing_automation",
    # Of the apps in data/enterprise_next.json: they run once the code is there.
    "appraisals": "pan_appraisals",
    "referrals": "pan_referrals",
    "calls": "pan_phone",
    "social_posts": "pan_social",
    "sendcloud": "pan_shipping",
    "whatsapp": "pan_whatsapp",
    "cleaning": "pan_data_cleaning",
}
# The load scripts that write into the tables themselves, with what direct.py has for that.
DIRECT = {"quality", "quality_checks", "shop_floor", "shop_floor_cost", "plm", "plm_changes",
          "maintenance", "appraisals", "referrals", "calls", "social_posts"}  # fmt: skip
# The ones for an app whose columns only the backup itself can tell: read by what they look like.
SHAPE = {"direct_debit", "helpdesk_more", "intrastat", "appraisals", "calls", "social_posts",
         "sendcloud", "whatsapp", "cleaning"}  # fmt: skip
# The ones that read what somebody drew in Studio, with what designs.py has for that.
DESIGNS = {"worksheets", "quality_sheets", "quality_answers"}


def needs() -> dict[str, dict[str, str]]:
    """{load script: {model: the methods and fields of the open app it uses}}"""
    return json.loads((HERE / "needs.json").read_text())


def load_script(name: str) -> str:
    """A load script as it runs, after kept.py: first whether the open app at the pinned
    commit has what the script uses, before anything is read or written."""
    text = (HERE / "loads" / f"{name}.py").read_text()
    for helper, names in (("direct", DIRECT), ("shape", SHAPE), ("designs", DESIGNS)):
        if name in names:
            text = f"{(HERE / 'loads' / f'{helper}.py').read_text()}\n{text}"
    return f"kept.needs({LOADS[name]!r}, {needs()[name]!r})\n{text}\nkept.done()\n"


@dataclass(frozen=True)
class Plan:
    install: list[str]
    repos: list[str]
    loads: list[str]


def plan(modules: list[str]) -> Plan:
    """For the Enterprise `modules` a backup has installed. The most it can be: some are left out
    when the backup turns out to have nothing for them (`WITH`)."""
    apps = coverage.look_up(modules)
    install = list(dict.fromkeys(m for a in apps for m in a.install))
    repos = list(dict.fromkeys(r for a in apps for r in a.repos))
    loads = [n for n, m in LOADS.items() if m in install and (HERE / f"loads/{n}.py").exists()]
    return Plan(install, repos, loads)


def as_dicts(modules: list[str]) -> list[dict]:
    """The apps for the report and the screens."""
    return [
        {"app": a.app, "verdict": a.verdict, "install": list(a.install), "note": a.note}
        for a in coverage.look_up(modules)
    ]


# Which open modules a backup has something for, asked of the database after Enterprise went. That
# puts the fields of a deferral on every invoice line and installs its bank connections by itself,
# so that a module is installed says nothing. These are only installed when the kept tables have a
# row for them: a company without a loan gets no menu for loans.
SCHEMA = "oom_enterprise"
# {open module: [(kept table, what a row has to be)]}: one row of one of them is enough. A `where`
# may only use the columns named after it: older versions have other tables and fewer columns.
WITH = {
    "pan_accounting_asset_change": [
        ("account_asset", "state = 'paused'", ("state",)),
        ("account_asset", "parent_id IS NOT NULL", ("parent_id",)),
    ],
    "pan_accounting_budget_analytic": [
        ("budget_analytic", "TRUE", ()),
        ("crossovered_budget", "TRUE", ()),
    ],
    "pan_accounting_budget_financial": [("account_report_budget", "TRUE", ())],
    "pan_shop_floor_cost": [
        ("mrp_workcenter", "employee_costs_hour > 0", ("employee_costs_hour",)),
        ("mrp_workcenter_productivity", "employee_cost > 0", ("employee_cost",)),
        ("mrp_workorder", "employee_costs_hour > 0", ("employee_costs_hour",)),
    ],
    "pan_accounting_loan": [("account_loan", "TRUE", ())],
    "pan_accounting_deferral": [
        ("account_move_deferred_rel", "TRUE", ()),
        ("account_move_line", "deferred_end_date IS NOT NULL", ("deferred_end_date",)),
    ],
    "pan_accounting_transfer": [("account_transfer_model", "TRUE", ())],
    "pan_accounting_fiscal_category": [
        ("account_fiscal_category", "TRUE", ()),
        ("account_disallowed_expenses_category", "TRUE", ()),
    ],
    "pan_accounting_bank_sync": [
        ("account_journal", "account_online_account_id IS NOT NULL", ("account_online_account_id",))
    ],
    # A type that only the installation made was never used, and nobody booked it.
    "pan_appointments": [
        ("appointment_type", "write_uid > 1 OR create_uid > 1", ("create_uid", "write_uid")),
        ("calendar_event", "appointment_type_id IS NOT NULL", ("appointment_type_id",)),
    ],
    "pan_timesheets": [
        # Hours in the week grid, approved or not. Every analytic line has the column.
        (
            "account_analytic_line",
            "id IN (SELECT id FROM account_analytic_line WHERE project_id IS NOT NULL)",
            ("validated",),
        ),
        ("hr_employee", "timesheet_manager_id IS NOT NULL", ("timesheet_manager_id",)),
        (
            "hr_employee",
            "last_validated_timesheet_date IS NOT NULL",
            ("last_validated_timesheet_date",),
        ),
        ("timer_timer", "timer_start IS NOT NULL", ("timer_start",)),
    ],
    "pan_field_service_worksheet": [
        (
            "worksheet_template",
            f"(write_uid > 1 OR create_uid > 1) AND id IN (SELECT d.id FROM {SCHEMA}.designs d "
            f"JOIN {SCHEMA}.asked a ON a.model = d.model AND a.relation = 'project.task')",
            ("create_uid", "write_uid"),
        ),
        ("project_task", "worksheet_template_id IS NOT NULL", ("worksheet_template_id",)),
    ],
}
WITH["pan_timesheets_sale"] = WITH["pan_timesheets"]
# A repository that only such a module needs.
REPOS = {
    "pan_accounting_deferral": ["https://github.com/OCA/account-closing"],
    "pan_appointments": ["https://github.com/pantalytics/odoo-open-appointments"],
    "pan_timesheets": ["https://github.com/pantalytics/odoo-open-timesheets"],
}

COLUMNS = (
    "SELECT coalesce(json_object_agg(name, columns), '{}') FROM (SELECT t.name, "
    "json_agg(json_build_array(t.kept, c.column_name)) AS columns "
    f"FROM {SCHEMA}.tables t JOIN information_schema.columns c "
    f"ON c.table_schema = '{SCHEMA}' AND c.table_name = t.kept GROUP BY t.name) x"
)


def question(install: list[str], columns: dict[str, list[list[str]]]) -> str:
    """SQL: a JSON list of the modules of `WITH` in `install` that have a row. `columns` is the
    answer to COLUMNS."""
    asked = []
    for module in install:
        some = []
        for table, where, needs in WITH.get(module, []):
            pairs = columns.get(table, [])
            if pairs and set(needs) <= {column for _kept, column in pairs}:
                some.append(f'EXISTS (SELECT 1 FROM {SCHEMA}."{pairs[0][0]}" WHERE {where})')
        if some:
            asked.append(f"('{module}', {' OR '.join(some)})")
    if not asked:
        return "SELECT '[]'"
    return (
        "SELECT coalesce(json_agg(m), '[]') "
        f"FROM (VALUES {', '.join(asked)}) x(m, wanted) WHERE wanted"
    )


def only(whole: Plan, found: list[str]) -> Plan:
    """The plan without the modules the backup has nothing for, and without what only they need."""
    gone = {m for m in whole.install if m in WITH and m not in found}
    repos = {url for m in gone for url in REPOS.get(m, [])}
    return Plan(
        [m for m in whole.install if m not in gone],
        [r for r in whole.repos if r not in repos],
        [n for n in whole.loads if LOADS[n] not in gone],
    )


def nothing_for(asked: Plan) -> set[str]:
    """The modules of `WITH` that are not in a plan `only` made: also those of an Enterprise app
    the backup never had. Most install themselves beside our app (`code.beside`), and none may
    come back that way."""
    return WITH.keys() - {*asked.install}
