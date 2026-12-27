"""An Enterprise backup with every app that has a load script, into the open apps.

    OOM_DOCKER=1 pytest -m docker tests/integration/test_docker_enterprise_all.py

One database (tests/fixtures/enterprise_stub/customer_all*.py) with links between the apps, the
whole pipeline, and what LOOKS names on what came out, record by record. From 18.0 on check_books.py
goes through the year after it, month by month. About fifteen minutes on
19.0; OOM_STUB_SERIES takes another version, one more upgrade each.
"""

import json
import os
import sys
import time
import zipfile
from pathlib import Path

import pytest

from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.resultsteps import problems
from odoo_open_migrate.runner.community import SETTLED, script
from odoo_open_migrate.runner.docker import DockerRunner

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import try_enterprise

SERIES = os.environ.get("OOM_STUB_SERIES", "19.0")
# What looks at the result, in this order, and the word it says so with.
LOOKS = {
    "check_all.py": "CHECK",
    "check_shop.py": "SHOP",
    "check_services.py": "SERVICES",
    "check_books.py": "BOOKS",  # the last: it lets a year pass
}
CORE = "/usr/lib/python3/dist-packages/odoo/addons"
pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="needs OOM_DOCKER=1"),
]


def with_keys(path) -> list[str]:
    with zipfile.ZipFile(path) as zf:
        return [name for name in zf.namelist() if b"KEY-" in zf.read(name)]


def test_every_app_lands_in_its_open_app(tmp_path):
    runner = DockerRunner(cache_dir=tmp_path / "cache")
    zipped = try_enterprise.make(runner, tmp_path / "make", SERIES, everything=True)
    p = Pipeline(JobStore(tmp_path / "jobs"), runner)
    with zipped.open("rb") as fh:
        job = p.upload(zipped.name, fh)
    job = p.set_target(job.id, "19.0")
    for app in job.apps:
        job = p.add_code(job.id, app.module, leave_out=True)
    while p.view(job.id)["checking"]:
        time.sleep(1)
    p.start(job.id)
    job = p.wait(job.id, 3600)
    assert job.state in ("done", "needs_review"), job.error

    if SERIES >= "18.0":  # the stand-in keys to a bank: in the backup, and nowhere after it
        assert "dump.sql" in with_keys(zipped)
        for path in (p.left_behind(job.id), p.result(job.id), p.result(job.id, "live")):
            assert with_keys(path) == [], path.name

    addons, look = p.job_dir(job.id) / "open" / "addons", tmp_path / "look"
    look.mkdir()
    looks = {k: v for k, v in LOOKS.items() if k != "check_books.py" or SERIES >= "18.0"}
    try:
        runner.restore(look, p.result(job.id))
        image = runner.image("odoo:19.0")
        with (look / "check.log").open("w") as fh:
            for name in looks:
                checks = (try_enterprise.STUB / name).read_text()
                runner.odoo(
                    look,
                    image,
                    [
                        "shell",
                        *runner.db_args(look),
                        "--no-http",
                        f"--addons-path={CORE},/mnt/addons/0",
                    ],
                    fh,
                    mounts=runner._packages(image, job.report["community"]["python"]),
                    addons=(addons,),
                    input=script(f"SOURCE = {SERIES!r}\n{checks}"),
                )
    finally:
        runner.cleanup(look)
    log = (look / "check.log").read_text().splitlines()
    said = [ln for ln in log if ln.startswith(tuple(LOOKS.values()))]
    found = problems(job.report["checks"])
    print("--- to look at", found)
    remarks = " ".join(json.loads((p.job_dir(job.id) / SETTLED).read_text())["remarks"])
    assert "Desk numbers: Helpdesk; Signed: none." in remarks
    # Check 1 also counts what the open apps make by themselves, so it may name a difference.
    assert (said, {c["n"] for c in found} - {1}) == ([f"{w} ok" for w in looks.values()], set())
