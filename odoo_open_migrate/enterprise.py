"""An Enterprise database becomes Community: what goes, what stays, what stands in the way.

There is no Enterprise code on the worker, so what is Enterprise is read from
the backup itself: every row of `ir_module_module` says its author and its
licence. Measured in docs/spikes/enterprise_to_community.md.

- **Enterprise's modules**: installed and under Odoo's Enterprise licence,
  whoever wrote them (Odoo ships partners' modules too, and code under that
  licence may not run without Enterprise); or by Odoo and not on OpenUpgrade's
  list of Community modules (a few carry LGPL and ship with Enterprise only).
- **Studio** (`studio_customization`) is the customer's: fields and views made
  by hand. It never has code, and it stays.
- **An app that depends on an Enterprise module** cannot come as it is. The
  person gives a version that does not, or leaves it out.

Taking a module out deletes the records it once loaded. For Odoo's own
furniture (views, menus, groups, reports: `goes`) that is right. Any other
record stays, whoever loaded it: an xml id does not say whether an order, a
product or a contact is in use.
"""

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import sources
from .job import App

STUDIO = "studio_customization"
LICENCE = "OEEL-1"
# Odoo itself, and not "Odoo Community Association (OCA)".
ODOO = re.compile(r"^\s*odoo(\s+s\.?\s?a\.?)?\s*$", re.IGNORECASE)

# Records of these models go with the Enterprise module that loaded them, and so do
# those of every `ir.` model. They describe the program, or have a kind only its code knows.
GOES = (
    "account.payment.method",
    "account.payment.method.line",
    "account.report",
    "account.report.column",
    "account.report.expression",
    "account.report.line",
    "barcode.rule",
    "digest.tip",
    "iap.service",
    "mail.activity.type",
    "mail.message.subtype",
    "mail.template",
    "onboarding.onboarding",
    "onboarding.onboarding.step",
    "payment.method",
    "payment.provider",
    "res.groups",
    "res.groups.privilege",
    "sms.template",
    "spreadsheet.dashboard",
    "spreadsheet.dashboard.group",
    "web_tour.tour",
    "website.configurator.feature",
    "website.menu",
    "website.page",
    "website.snippet.filter",
)


def goes(model: str) -> bool:
    """A record of `model` goes with the Enterprise module that loaded it."""
    return model.startswith("ir.") or model in GOES


def goes_sql(column: str) -> str:
    """`goes` as SQL on a column that holds a model's name."""
    names = ", ".join(f"'{m}'" for m in GOES)
    return f"({column} LIKE 'ir.%' OR {column} IN ({names}))"


@dataclass(frozen=True)
class Installed:
    """One installed module as the backup's module table has it."""

    name: str
    author: str
    licence: str
    depends: tuple[str, ...] = ()


@dataclass
class Found:
    modules: list[str] = field(default_factory=list)  # Enterprise's, sorted
    needed_by: dict[str, list[str]] = field(default_factory=dict)  # app -> Enterprise modules


def find(installed: list[Installed], community: set[str]) -> Found:
    """`community`: the names of Odoo's own Community modules on this version."""
    ours = {
        m.name
        for m in installed
        if m.name != STUDIO
        and (m.licence == LICENCE or (ODOO.match(m.author) and m.name not in community))
    }
    needed = {
        m.name: sorted(set(m.depends) & ours)
        for m in installed
        if m.name not in ours and m.name != STUDIO and set(m.depends) & ours
    }
    return Found(sorted(ours), needed)


def depends_detail(names: list[str]) -> str:
    more = f" and {len(names) - 3} more" if len(names) > 3 else ""
    return (
        f"It needs Odoo Enterprise ({', '.join(names[:3])}{more}). "
        "Add a version that does not, or leave it out."
    )


def without(modules: dict[str, str], leaving) -> dict[str, str]:
    """The installed modules that come along as apps: not Enterprise's, not Studio's."""
    if not leaving:
        return modules
    out = {*leaving, STUDIO}
    return {name: version for name, version in modules.items() if name not in out}


def explain(apps: list[App], report: dict | None) -> None:
    """Say at each app that needs Enterprise why the code it has now will not do."""
    needed = (report or {}).get("needed_by", {})
    for app in apps:
        if app.state == "needs_code" and (app.was or app.module) in needed:
            app.detail = depends_detail(needed[app.was or app.module])


def refuse_code(job_dir: Path, app: App, leaving) -> None:
    """`needs_enterprise`: the code given for `app` depends on a module that leaves."""
    if not leaving or app.state != "found":
        return
    folder = sources.code_dir(job_dir, app.module)
    depends = sources.read_manifest(folder / app.module).get("depends") or []
    names = sorted(set(leaving) & {d for d in depends if isinstance(d, str)})
    if names:
        shutil.rmtree(folder, ignore_errors=True)
        raise sources.CodeRefused("needs_enterprise", depends_detail(names))


def as_report(found: Found) -> dict:
    """What `report.enterprise` holds from the upload on; the run adds `left_behind`."""
    return {"modules": found.modules, "needed_by": found.needed_by}
