"""An Enterprise backup to Community, start to end, on made-up data.

    python scripts/try_enterprise.py 19.0 [--all] [--open-apps] [--work <folder>]
        [--zip <backup.zip> [--keep-databases]]

Makes a database on the stand-in Enterprise modules (tests/fixtures/enterprise_stub: their
shapes, none of Odoo's code), backs it up, runs the pipeline on it in Docker as the server
would, and says what the report says. `--open-apps` also installs the real open apps for it;
without, the data of the stand-ins goes to the zip of what stayed behind. The folder is kept.
`--keep-databases` leaves `ref` and `work` in the container `oom-<job>-db`, to find out why a
check failed: the server removes them when the job is done. Remove `oom-<job>*` afterwards.
"""

import argparse
import io
import json
import re
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from odoo_open_migrate.community import plan as plan_mod  # noqa: E402
from odoo_open_migrate.job import JobStore  # noqa: E402
from odoo_open_migrate.pipeline import Pipeline  # noqa: E402
from odoo_open_migrate.runner.community import script  # noqa: E402
from odoo_open_migrate.runner.docker import DockerRunner  # noqa: E402

STUB = ROOT / "tests" / "fixtures" / "enterprise_stub"


CORE = ["contacts", "account", "project"]
# Every app with a load script (`--all`), and Payroll, which nothing takes over.
CORE_ALL = [*CORE, "sale_management", "hr_timesheet", "spreadsheet_dashboard", "stock", "purchase"]
CORE_ALL += ["sale_stock", "website_sale", "mrp_account"]
CORE_ALL += ["repair", "sale_loyalty", "pos_sale"]  # Open Rental has a module beside each
ALL = [
    "account_accountant",
    "appointment",
    "approvals",
    "approvals_purchase",
    "documents",
    "documents_spreadsheet",
    "helpdesk",
    "helpdesk_fsm",
    "helpdesk_sale",
    "helpdesk_timesheet",
    "hr_payroll",
    "industry_fsm",
    "industry_fsm_report",
    "knowledge",
    "maintenance_worksheet",
    "marketing_automation",
    "marketing_automation_sms",
    "mrp_plm",
    "mrp_workorder",
    "planning",
    "project_forecast",
    "quality",
    "quality_control",
    "quality_mrp",
    "sale_planning",
    "sale_renting",
    "sale_stock_renting",
    "sale_subscription",
    "sale_timesheet_enterprise",
    "sign",
    "spreadsheet_dashboard_edition",
    "stock_barcode",
    "timesheet_grid",
    "website_sale_renting",
]
# What only came with 18.0; fiscal categories had another name there.
SINCE_18 = ["account_auto_transfer", "account_loans", "account_online_synchronization"]


def apps_of(series: str) -> list[str]:
    major = int(series.split(".")[0])
    if major < 18:
        return ALL
    fiscal = "account_fiscal_categories" if major >= 19 else "account_disallowed_expenses"
    return [*ALL, *SINCE_18, fiscal]


def stand_ins(folder: Path, series: str) -> Path:
    """The stand-in modules as `series` writes them."""
    addons = folder / "stub"
    for path in STUB.rglob("*"):
        if path.is_file() and path.suffix != ".pyc":
            text = path.read_text()
            if int(series.split(".")[0]) < 18:  # 18.0 renamed both
                text = text.replace("list,form", "tree,form")
                text = text.replace(
                    "<chatter/>",
                    '<div class="oe_chatter"><field name="message_ids"/></div>',
                )
            target = addons / path.relative_to(STUB)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
    return addons


def customer(addons: Path, everything: bool) -> str:
    """What the customer entered, as one script for `odoo shell`."""
    names = ["customer.py"]
    if everything:
        names += ["customer_all.py", *(f"customer_all{n}.py" for n in range(2, 10))]
    return "\n".join((addons / name).read_text() for name in names)


def make(runner: DockerRunner, folder: Path, series: str, everything: bool = False) -> Path:
    """A backup zip of a database with the stand-ins on it and a customer's records;
    `everything`: with every app that has a load script, not only Helpdesk."""
    folder.mkdir(parents=True, exist_ok=True)
    runner.make_demo(folder, series, CORE_ALL if everything else CORE)
    image = runner.image(f"odoo:{series}")
    addons = stand_ins(folder, series)
    base = [*runner.db_args(folder), "--no-http"]
    base += ["--addons-path=/usr/lib/python3/dist-packages/odoo/addons,/mnt/addons/0"]
    apps = ",".join(["x_ticket_quote", *(apps_of(series) if everything else [])])
    with (folder / "make.log").open("w") as fh:
        for args, text in (
            ([*base, "--stop-after-init", "-i", apps], ""),
            (["shell", *base], script(customer(addons, everything))),
        ):
            if runner.odoo(folder, image, args, fh, addons=(addons,), input=text) != 0:
                raise SystemExit(f"making the backup failed, see {folder}/make.log")
    if ("CUSTOMER all ok" if everything else "CUSTOMER ok") not in (
        folder / "make.log"
    ).read_text():
        raise SystemExit(f"the customer's records failed, see {folder}/make.log")
    out = folder / f"enterprise-{series}.zip"
    runner.pack(folder, out, series)
    runner.cleanup(folder)
    return out


def lean_app() -> bytes:
    """New code for the customer's app that works without Enterprise: its field on the contact."""
    files = {
        "__manifest__.py": '{"name": "Support note", "version": "19.0.1.0.0", '
        '"license": "LGPL-3", "depends": ["contacts"]}',
        "__init__.py": "from . import models",
        "models.py": "from odoo import fields, models\n\n\nclass Partner(models.Model):\n"
        '    _inherit = "res.partner"\n\n    support_note = fields.Char()\n',
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in files.items():
            z.writestr(f"x_ticket_quote/{name}", text)
    return out.getvalue()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("series")
    ap.add_argument("--open-apps", action="store_true")
    ap.add_argument("--all", action="store_true", help="every app with a load script")
    ap.add_argument("--keep-app", action="store_true", help="the customer's app gets new code")
    ap.add_argument("--work", type=Path, default=None)
    ap.add_argument("--zip", type=Path, default=None, help="use this backup, make none")
    ap.add_argument("--keep-databases", action="store_true", help="to look at afterwards")
    a = ap.parse_args()
    work = a.work or Path(tempfile.mkdtemp(prefix="oom-enterprise-"))
    runner = DockerRunner()
    if a.keep_databases:
        runner.cleanup = lambda job_dir: None
    if not a.open_apps:
        plan_mod.plan = lambda modules: plan_mod.Plan([], [], [])
    backup = a.zip or make(runner, work / f"make{re.sub(r'[^0-9]', '', a.series)}", a.series, a.all)
    started = time.monotonic()
    pipeline = Pipeline(JobStore(work / "jobs"), runner)
    with backup.open("rb") as fh:
        job = pipeline.upload(backup.name, fh)
    print(f"job {job.id} in {work}: {job.edition} {job.source} {job.state} {job.error or ''}")
    if job.state == "failed":
        return 1
    job = pipeline.set_target(job.id, "19.0")
    print("steps:", job.hops, "apps:", [(x.module, x.state, x.detail) for x in job.apps])
    for app in job.apps:  # the customer's own app leans on Enterprise: left out
        if a.keep_app:
            job = pipeline.add_code(job.id, app.module, zip_data=lean_app())
        else:
            job = pipeline.add_code(job.id, app.module, leave_out=True)
    while pipeline.view(job.id)["checking"]:
        time.sleep(1)
    pipeline.start(job.id)
    job = pipeline.wait(job.id, 3600)
    print(f"{job.state} in {time.monotonic() - started:.0f} s", job.error or "")
    print(json.dumps({k: v for k, v in job.report.items() if k != "enterprise"}, indent=1))
    return 0 if job.state == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
