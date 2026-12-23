"""An Enterprise 19.0 backup becomes Community, for real (docs/spikes/enterprise_to_community.md).

There is no Enterprise code or data in this repository, so the backup comes from
outside: a demo database made with a licensed Enterprise checkout, zipped by Odoo.

    OOM_DOCKER=1 OOM_ENTERPRISE_ZIP=/path/demo.zip pytest -m docker tests/integration/test_docker_convert.py
"""  # noqa: E501

import json
import os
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
    job = p.set_target(p.wait_check(job.id).id, "19.0")
    assert job.state == "ready", [a for a in job.apps if a.state == "needs_code"]
    p.start(job.id)
    job = p.wait(job.id, 1800)
    assert job.state == "done", job.error
    checks = {c["n"]: c for c in job.report["checks"]}
    assert all(checks[n]["ok"] for n in range(1, 9)), [c for c in checks.values() if not c["ok"]]
    assert job.report["enterprise"]["left_behind"]
    result = backup.read(p.result(job.id))
    assert (result.edition, result.series) == ("community", "19.0")
    assert not set(job.leaving) & set(result.modules)
    with zipfile.ZipFile(p.result(job.id)) as zf:
        assert not json.loads(zf.read("manifest.json"))["version"].endswith("+e")
