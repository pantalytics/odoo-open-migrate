import re

import pytest

from odoo_open_migrate.community import coverage
from odoo_open_migrate.community.coverage import LOST, NOT_NEEDED, PARTLY, REPLACED, look_up


def one(module):
    (app,) = look_up([module])
    return app


def test_modules_of_one_app_are_one_answer():
    (app,) = look_up(["sale_subscription", "website_sale_subscription", "sale_subscription"])
    assert app.app == "Subscriptions"
    assert app.verdict == REPLACED
    assert "product_contract" in app.install
    assert "https://github.com/OCA/contract" in app.repos
    assert app.modules == ("sale_subscription", "website_sale_subscription")


@pytest.mark.parametrize(
    ("module", "name", "verdict"),
    [
        ("account_accountant", "Accounting", REPLACED),
        ("account_asset", "Accounting", REPLACED),
        ("account_loans", "Loans", REPLACED),
        ("account_auto_transfer", "Automatic transfers", REPLACED),
        ("account_fiscal_categories", "Fiscal categories", REPLACED),
        ("account_disallowed_expenses", "Fiscal categories", REPLACED),
        ("account_disallowed_expenses_fleet", "Fiscal categories", REPLACED),
        ("account_online_synchronization", "Bank synchronization", PARTLY),
        ("l10n_nl_reports", "Dutch tax reports", PARTLY),
        ("l10n_de_reports", "Country tax reports and audit files", LOST),
        ("l10n_nl_hr_payroll", "Payroll", LOST),
        ("documents_hr_payroll", "Payroll", LOST),
        ("l10n_be_pos_blackbox", "Certified cash registers", LOST),
        ("l10n_us_check_printing", "Check printing layouts", LOST),
        ("l10n_mx_edi_stock", "Country electronic invoicing", LOST),
        ("documents_spreadsheet", "Dashboards and spreadsheets", PARTLY),
        ("documents_project", "Documents", REPLACED),
        ("website_helpdesk_knowledge", "Knowledge", REPLACED),
        ("helpdesk_fsm", "Field Service from tickets", REPLACED),
        ("pos_iot_six", "Payment terminals", LOST),
        ("pos_iot", "IoT box", LOST),
        ("marketing_automation", "Marketing Automation", REPLACED),
        ("marketing_automation_crm", "Marketing Automation", REPLACED),
        ("marketing_automation_sms", "Text messages in campaigns", REPLACED),
        ("planning", "Planning", REPLACED),
        ("planning_holidays", "Planning with time off", REPLACED),
        ("sale_planning", "Planning with sales", REPLACED),
        ("project_forecast", "Planning with projects", REPLACED),
        ("sale_renting", "Rental", REPLACED),
        ("sale_mrp_renting", "Rental", REPLACED),
        ("sale_stock_renting", "Rental with stock", REPLACED),
        ("website_sale_renting", "Rental on the website", REPLACED),
        ("website_sale_stock_renting", "Rental on the website with stock", REPLACED),
        ("pos_sale_stock_renting", "Rental in Point of Sale", REPLACED),
        ("website_appointment_sale", "Appointments", REPLACED),
        ("timesheet_grid_holidays", "Timesheets grid and timer", REPLACED),
        ("sale_timesheet_enterprise", "Invoicing of approved hours", REPLACED),
        ("industry_fsm_report", "Field Service worksheets", REPLACED),
        ("quality_control_worksheet", "Worksheets of quality", REPLACED),
        ("maintenance_worksheet", "Worksheets of maintenance", LOST),
        ("mrp_maintenance", "Maintenance in manufacturing", REPLACED),
        ("worksheet", "Screens", NOT_NEEDED),
        ("web_studio", "Studio", PARTLY),
        ("approvals", "Approvals", REPLACED),
        ("approvals_purchase_stock", "Approvals to purchase orders", REPLACED),
        ("stock_barcode", "Barcode", REPLACED),
        ("stock_barcode_picking_batch", "Barcode for batches and waves", REPLACED),
        ("stock_barcode_mrp", "Barcode in manufacturing", REPLACED),
        ("product_barcodelookup", "Barcode lookup", PARTLY),
        ("account_3way_match", "Three-way matching of bills", REPLACED),
        ("project_enterprise", "Project timeline", REPLACED),
        ("web_enterprise", "Screens", NOT_NEEDED),
        # gone in 19.0, still in older backups
        ("account_sepa", "Accounting", REPLACED),
        ("helpdesk_sale_coupon", "Helpdesk", REPLACED),
        ("hr_contract_sign", "Sign", REPLACED),
        ("project_mrp_workorder_account", "Shop Floor", REPLACED),
        ("social_media_something", "Social Marketing", LOST),
    ],
)
def test_module(module, name, verdict):
    assert (one(module).app, one(module).verdict) == (name, verdict)


def test_a_module_nobody_knows_is_lost_under_its_own_name():
    app = one("some_new_thing")
    assert (app.app, app.verdict, app.install) == ("some_new_thing", LOST, ())


def test_nothing_installed_is_nothing_to_say():
    assert look_up([]) == []


def test_the_table_is_whole():
    table = coverage.table()
    keys = set(table["apps"])
    used = set(table["modules"].values()) | {key for _glob, key in table["patterns"]}
    assert used == keys | {NOT_NEEDED}
    commits = table["looked_at"]["commits"]
    assert all(re.fullmatch(r"[0-9a-f]{12}", commit) for commit in commits.values())
    for key, app in table["apps"].items():
        assert set(app) == {"app", "verdict", "install", "repos", "note"}, key
        assert app["verdict"] in (REPLACED, PARTLY, LOST), key
        assert bool(app["install"]) == bool(app["repos"]), key
        assert set(app["repos"]) <= set(commits), key
        assert app["install"] if app["verdict"] == REPLACED else True, key
        assert not (app["install"] and app["verdict"] == LOST), key
        assert app["note"].endswith(".") and "\u2014" not in app["note"], key
    names = [app["app"] for app in table["apps"].values()]
    assert len(names) == len(set(names))


def test_an_exact_name_only_where_the_patterns_say_something_else():
    table = coverage.table()
    for module, key in table["modules"].items():
        by_pattern = next(
            (k for g, k in table["patterns"] if coverage.fnmatchcase(module, g)), None
        )
        assert by_pattern != key, module
