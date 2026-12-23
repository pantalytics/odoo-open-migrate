"""An Enterprise backup becomes Community, for real (docs/spikes/enterprise_to_community.md).

There is no Enterprise code or data in this repository, so the backup comes from
outside: a demo database made with a licensed Enterprise checkout, zipped by Odoo.

    OOM_DOCKER=1 OOM_ENTERPRISE_ZIP=/path/demo.zip pytest -m docker tests/integration/test_docker_enterprise.py
"""  # noqa: E501

import json
import os
import time
import zipfile
from pathlib import Path

import pytest

from odoo_open_migrate import backup
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner.docker import DockerRunner

ZIP = os.environ.get("OOM_ENTERPRISE_ZIP", "")
pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(
        os.environ.get("OOM_DOCKER") != "1" or not ZIP,
        reason="set OOM_DOCKER=1 and OOM_ENTERPRISE_ZIP to run",
    ),
]


def test_enterprise_becomes_community(tmp_path):
    p = Pipeline(JobStore(tmp_path / "jobs"), DockerRunner(cache_dir=tmp_path / "cache"))
    with Path(ZIP).open("rb") as fh:
        job = p.upload("demo.zip", fh)
    job = p.set_target(job.id, "19.0")
    assert job.state == "ready", [a for a in job.apps if a.state == "needs_code"]
    while p.view(job.id)["checking"]:
        time.sleep(1)
    p.start(job.id)
    job = p.wait(job.id, 3600)
    assert job.state == "done", job.error
    checks = {c["n"]: c for c in job.report["checks"]}
    assert all(checks[n]["ok"] for n in range(1, 9)), [c for c in checks.values() if not c["ok"]]
    assert job.report["community"]["installed"] and job.report["community"]["tables"]
    assert p.left_behind(job.id).stat().st_size
    result = backup.read(p.result(job.id))
    assert (result.edition, result.series) == ("community", "19.0")
    assert not set(p.enterprise_modules(job)) & set(result.modules)
    with zipfile.ZipFile(p.result(job.id)) as zf:
        assert not json.loads(zf.read("manifest.json"))["version"].endswith("+e")
