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
    "payments": "pan_accounting",
    "loans": "pan_accounting_loan",
    "deferrals": "pan_accounting_deferral",
    "transfers": "pan_accounting_transfer",
    "fiscal_categories": "pan_accounting_fiscal_category",
    "bank_sync": "pan_accounting_bank_sync",
    "subscriptions": "product_contract",
    "helpdesk": "pan_helpdesk",
    "field_service": "pan_field_service",
    "sign": "pan_sign",
    "knowledge": "document_page",
    "planning": "pan_planning",
    "planning_project": "pan_planning_project",
    "planning_sale": "pan_planning_sale",
    "planning_repeats": "pan_planning",
    "barcode": "pan_barcode",
    "approvals": "pan_approvals",
    "approvals_purchase": "pan_approvals_purchase",
    "rental": "pan_rental",
    "rental_orders": "pan_rental",
    "rental_stock": "pan_rental_stock",
    "rental_website": "pan_website_rental",
    "documents": "pan_documents",
    "dashboards": "pan_dashboards",
    "marketing": "pan_marketing_automation",
    "marketing_people": "pan_marketing_automation",
}


def needs() -> dict[str, dict[str, str]]:
    """{load script: {model: the methods and fields of the open app it uses}}"""
    return json.loads((HERE / "needs.json").read_text())


def load_script(name: str) -> str:
    """A load script as it runs, after kept.py: first whether the open app at the pinned
    commit has what the script uses, before anything is read or written."""
    text = (HERE / "loads" / f"{name}.py").read_text()
    return f"kept.needs({LOADS[name]!r}, {needs()[name]!r})\n{text}\nkept.done()\n"


@dataclass(frozen=True)
class Plan:
    install: list[str]
    repos: list[str]
    loads: list[str]


def plan(modules: list[str]) -> Plan:
    """For the Enterprise `modules` a backup has installed. The most it can be: some are left out
    when the backup turns out to have nothing for them (wanted.py)."""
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
