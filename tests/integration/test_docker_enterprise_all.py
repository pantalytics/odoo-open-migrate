"""An Enterprise backup with every app that has a load script, into the open apps.

    OOM_DOCKER=1 pytest -m docker tests/integration/test_docker_enterprise_all.py

One database (tests/fixtures/enterprise_stub/customer_all*.py) with links between the apps, the
whole pipeline, and check_all.py on what came out, record by record. From 18.0 on check_books.py
goes through the year after it, month by month. About fifteen minutes on
19.0; OOM_STUB_SERIES takes another version, one more upgrade each.
"""

import os
import sys
import time
from pathlib import Path

import pytest

from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.resultsteps import problems
from odoo_open_migrate.runner.community import script
from odoo_open_migrate.runner.docker import DockerRunner

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import try_enterprise

SERIES = os.environ.get("OOM_STUB_SERIES", "19.0")
CORE = "/usr/lib/python3/dist-packages/odoo/addons"
pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="needs OOM_DOCKER=1"),
]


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

    addons, look = p.job_dir(job.id) / "open" / "addons", tmp_path / "look"
    look.mkdir()
    looks = ["check_all.py", *(["check_books.py"] if SERIES >= "18.0" else [])]
    try:
        runner.restore(look, p.result(job.id))
        image = runner.image("odoo:19.0")
        with (look / "check.log").open("w") as fh:
            for name in looks:  # the last lets a year pass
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
    said = [
        ln
        for ln in (look / "check.log").read_text().splitlines()
        if ln.startswith(("CHECK", "BOOKS"))
    ]
    found = problems(job.report["checks"])
    print("--- to look at", found)
    # Check 1 also counts what the open apps make by themselves, so it may name a difference.
    assert (said, {c["n"] for c in found} - {1}) == (
        [f"{'BOOKS' if name == 'check_books.py' else 'CHECK'} ok" for name in looks],
        set(),
    )
