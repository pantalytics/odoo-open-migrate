"""A Community 19.0 backup through a job without a version hop, for real.

The database holds two apps not from Odoo: `x_note`, which gets newer code, and `x_gone`,
which is left out. A standard view and a mail template of Odoo's were changed by hand: they
must come out as they went in.

    OOM_DOCKER=1 pytest -m docker -s tests/integration/test_docker_same_version.py

With OOM_SAME_VERSION_ZIP a filled backup (scripts/make_test_zip.py <out.zip> 19.0) goes
through as well.
"""

import io
import json
import os
import secrets
import shutil
import time
import zipfile
from pathlib import Path

import pytest

from odoo_open_migrate import backup
from odoo_open_migrate.community import steps
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.resultsteps import problems
from odoo_open_migrate.runner.docker import DockerRunner
from odoo_open_migrate.runner.dockerbase import CORE_ADDONS

ZIP = os.environ.get("OOM_SAME_VERSION_ZIP", "")
pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="set OOM_DOCKER=1 to run"),
]

EDIT = """\
view = env.ref('base.view_partner_tree')
view.arch_db = view.arch_db.replace('<list ', '<list limit="33" ', 1)
env.ref('sale.email_template_edi_sale').subject = 'Edited by hand'
env['res.partner'].create({'name': 'Test Customer BV', 'x_note': 'kept'})
env.cr.commit()
print('OOM edited', 'limit="33"' in view.arch_db)
"""

VIEW = "SELECT arch_db::text LIKE '%limit=%33%' AS edited FROM ir_ui_view v JOIN ir_model_data d "
VIEW += "ON d.model = 'ir.ui.view' AND d.res_id = v.id AND d.name = 'view_partner_tree'"
MAIL = "SELECT subject::text LIKE '%Edited by hand%' AS edited FROM mail_template t "
MAIL += "JOIN ir_model_data d ON d.model = 'mail.template' AND d.res_id = t.id "
MAIL += "AND d.name = 'email_template_edi_sale'"


def module(name: str, version: str, *fields: str) -> dict[str, str]:
    lines = "".join(f"    {f} = fields.Char()\n" for f in fields) or "    pass\n"
    return {
        f"{name}/__manifest__.py": repr(
            {"name": name, "version": version, "depends": ["base"], "license": "LGPL-3"}
        ),
        f"{name}/__init__.py": "from . import models\n",
        f"{name}/models.py": "from odoo import fields, models\n\n\nclass Partner(models.Model):\n"
        f"    _inherit = 'res.partner'\n\n{lines}",
    }


def zipped(files: dict[str, str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return out.getvalue()


def make_backup(runner: DockerRunner, folder: Path, out: Path) -> None:
    job = folder / f"seed{secrets.token_hex(3)}"
    addons = job / "addons"
    files = module("x_note", "19.0.1.0.0", "x_note") | module("x_gone", "19.0.1.0.0", "x_gone")
    for name, text in files.items():
        (addons / name).parent.mkdir(parents=True, exist_ok=True)
        (addons / name).write_text(text)
    try:
        runner.make_demo(job, "19.0", ["sale_management"])
        base = [*runner.db_args(job), "--no-http", f"--addons-path={CORE_ADDONS},/mnt/addons/0"]
        with (job / "logs" / "seed.log").open("w") as fh:
            image = runner.image("odoo:19.0")
            install = [*base, "--stop-after-init", "-i", "x_note,x_gone"]
            assert runner.odoo(job, image, install, fh, addons=(addons,)) == 0
            assert runner.odoo(job, image, ["shell", *base], fh, addons=(addons,), input=EDIT) == 0
        runner.pack(job, out, "19.0")
    finally:
        runner.cleanup(job)
        shutil.rmtree(job, ignore_errors=True)


def through(p: Pipeline, path: Path, code: dict[str, bytes], out: tuple[str, ...] = ()):
    with path.open("rb") as fh:
        job = p.upload(path.name, fh)
    assert job.state == "uploaded", job.error
    job = p.set_target(job.id, "19.0")
    assert job.hops == [steps.SAME_VERSION]
    for name, data in code.items():
        p.add_code(job.id, name, zip_data=data)
    for name in out:
        p.add_code(job.id, name, leave_out=True)
    while p.view(job.id)["checking"]:
        time.sleep(1)
    started = time.monotonic()
    p.start(job.id)
    job = p.wait(job.id, 3600)
    if job.state == "needs_fix":  # it keeps its containers for a rerun
        print(p.read_log(job.id))
        p.delete(job.id)
    assert job.state == "done", (job.error, problems(job.report.get("checks", [])))
    print(f"\n--- {path.name}: {time.monotonic() - started:.0f} s, {job.report['hops']}")
    for c in job.report["checks"]:
        print(c["n"], c["ok"], c["name"], "|", c["detail"])
    checks = {c["n"]: c for c in job.report["checks"]}
    assert all(checks[n]["ok"] for n in (*range(1, 10), 13, 14)), [
        c for c in checks.values() if not c["ok"]
    ]
    result = backup.read(p.result(job.id))
    assert (result.series, result.edition, result.has_filestore) == ("19.0", "community", True)
    return job, result


def test_apps_get_their_code_and_the_rest_stays(tmp_path):
    runner = DockerRunner()
    source = tmp_path / "same.zip"
    make_backup(runner, tmp_path, source)
    p = Pipeline(JobStore(tmp_path / "jobs"), runner)
    new = zipped(module("x_note", "19.0.1.1.0", "x_note", "x_more"))
    job, result = through(p, source, {"x_note": new}, ("x_gone",))
    assert result.modules["x_note"] == "19.0.1.1.0" and "x_gone" not in result.modules
    # The result, restored again: what was changed by hand is as it was.
    again = tmp_path / f"again{secrets.token_hex(3)}"
    again.mkdir()
    try:
        runner.restore(again, p.result(job.id))
        assert runner.query(again, "ref", VIEW) == [{"edited": True}]
        assert runner.query(again, "ref", MAIL) == [{"edited": True}]
        fields = "SELECT x_note, x_more FROM res_partner WHERE name = 'Test Customer BV'"
        assert runner.query(again, "ref", fields) == [{"x_note": "kept", "x_more": None}]
        on = "SELECT count(*) AS n FROM ir_cron WHERE active"
        assert runner.query(again, "ref", on) == [{"n": 0}]
        if os.environ.get("OOM_MEASURE_UPDATE_ALL"):  # docs/spikes/same_version.md
            measure(runner, again, p.job_dir(job.id) / "code" / "x_note")
    finally:
        runner.cleanup(again)


def measure(runner, job, addons) -> None:
    started = time.monotonic()
    args = [*runner.db_args(job), "--no-http", "--stop-after-init", "--update=all"]
    args += [f"--addons-path={CORE_ADDONS},/mnt/addons/0"]
    with (job / "logs" / "all.log").open("w") as fh:
        assert runner.odoo(job, runner.image("odoo:19.0"), args, fh, addons=(addons,)) == 0
    view, mail = (runner.query(job, "work", sql) for sql in (VIEW, MAIL))
    seconds = time.monotonic() - started
    print(f"--- --update=all: {seconds:.0f} s, view {view}, mail template {mail}")


@pytest.mark.skipif(not ZIP, reason="set OOM_SAME_VERSION_ZIP to run")
def test_a_filled_backup_comes_out_the_same(tmp_path):
    p = Pipeline(JobStore(tmp_path / "jobs"), DockerRunner())
    job, result = through(p, Path(ZIP), {})
    assert result.modules == backup.read(Path(ZIP)).modules
    with zipfile.ZipFile(p.result(job.id)) as zf:
        assert json.loads(zf.read("manifest.json"))["major_version"] == "19.0"
        after = {n for n in zf.namelist() if n.startswith("filestore/")}
    with zipfile.ZipFile(ZIP) as zf:
        assert {n for n in zf.namelist() if n.startswith("filestore/")} <= after
