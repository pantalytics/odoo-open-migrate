"""What the open apps step installs, from where, and which load scripts run after it."""

from dataclasses import dataclass
from pathlib import Path

from . import coverage

HERE = Path(__file__).parent
# {load script: the open module it fills}, in the order they run: a script may point to
# what an earlier one made (a field service job to its ticket).
LOADS = {
    "accounting": "pan_accounting",
    "payments": "pan_accounting",
    "subscriptions": "product_contract",
    "helpdesk": "pan_helpdesk",
    "field_service": "pan_field_service",
    "documents": "pan_documents",
    "sign": "pan_sign",
    "knowledge": "document_page",
    "dashboards": "pan_dashboards",
}


@dataclass(frozen=True)
class Plan:
    install: list[str]
    repos: list[str]
    loads: list[str]


def plan(modules: list[str]) -> Plan:
    """For the Enterprise `modules` a backup has installed."""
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
