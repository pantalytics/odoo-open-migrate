"""The records an update of modules would delete (keep/oom_keep), as far as it goes without Odoo.
With Odoo: tests/integration/test_docker_keep.py."""

import ast
from pathlib import Path

from odoo_open_migrate import keep
from odoo_open_migrate.runner import fixes


def lists() -> dict:
    """The lists of `oom_keep`, which only Odoo can import."""
    tree = ast.parse((Path(keep.__file__).parent / "oom_keep" / "__init__.py").read_text())
    assigned = [n for n in tree.body if isinstance(n, ast.Assign)]
    names = {"PROGRAM", "SETUP", "RECORDS"}
    return {
        n.targets[0].id: set(ast.literal_eval(n.value))
        for n in assigned
        if getattr(n.targets[0], "id", "") in names
    }


def test_an_update_and_an_app_left_out_let_the_same_records_go():
    ours = {n: set(getattr(fixes, n)) for n in ("PROGRAM", "SETUP", "RECORDS")}
    assert lists() == ours


def test_no_record_of_a_customers_business_is_in_the_lists():
    program, setup = tuple(fixes.PROGRAM), set(fixes.SETUP)
    for model in (
        "res.partner", "res.users", "product.template", "product.product", "hr.employee",
        "project.project", "project.task.type", "crm.stage", "account.tax", "account.journal",
        "account.account", "uom.uom", "mailing.contact", "stock.warehouse", "resource.calendar",
    ):  # fmt: skip
        assert model not in setup and not model.startswith(program), model


def test_leaving_an_app_out_lets_go_of_the_customers_records_first():
    said = fixes.uninstall_script("their_app")
    compile(said, "uninstall", "exec")
    assert said.index("DELETE FROM ir_model_data") < said.index("button_immediate_uninstall")
