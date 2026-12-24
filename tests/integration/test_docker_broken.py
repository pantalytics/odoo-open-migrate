"""What a person made on `mobile`, a field 19.0 does not have: the contact still opens, and each
is named with where it is.

    OOM_DOCKER=1 pytest -m docker tests/integration/test_docker_broken.py    (about six minutes)
"""

import os
import secrets
from pathlib import Path

import pytest

from odoo_open_migrate import compare
from odoo_open_migrate.runner.community import script
from odoo_open_migrate.runner.docker import DockerRunner

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="set OOM_DOCKER=1 to run"),
]

FILLED = Path(__file__).resolve().parents[1] / "fixtures" / "filled"
OWN_FIELDS = """
m = env["ir.model"]._get("res.partner")
for name, kind in (("x_rebate", "float"), ("x_country_code", "char")):
    env["ir.model.fields"].create(
        {"name": name, "field_description": name, "model_id": m.id, "ttype": kind}
    )
env.cr.commit()
"""


def test_what_named_a_gone_field_is_adjusted_or_named(tmp_path):
    runner, tag = DockerRunner(runtime=os.environ.get("OOM_JOB_RUNTIME", "")), secrets.token_hex(3)
    seed, job = tmp_path / f"seed{tag}", tmp_path / f"job{tag}"
    seed.mkdir()
    job.mkdir()
    helpers = (FILLED / "customer.py").read_text().split("\n@part\n")[0]
    text = helpers + OWN_FIELDS + (FILLED / "broken.py").read_text()
    try:
        runner.make_demo(seed, "18.0", ["contacts", "base_automation"], script(text))
        log = (seed / "logs" / "demo-18.0.log").read_text()
        assert "BROKEN failed []" in log, log[-3000:]
        runner.pack(seed, tmp_path / "broken.zip", "18.0")
        runner.cleanup(seed)
        runner.restore(job, tmp_path / "broken.zip")
        result = runner.hop(job, ("18.0", "19.0"), [], [], [])
        assert result.ok, result.error_tail
        logs = sorted((job / "logs").glob("1*.log"))
        checks = {
            c["n"]: c
            for c in compare.quality(runner, job, logs, hops=["18.0 to 19.0"], target="19.0")
        }
        views = "SELECT name, active FROM ir_ui_view WHERE name ~ 'mobile|Mobile'"
        left = {r["name"]: r["active"] for r in runner.query(job, "work", views)}
    finally:
        runner.cleanup(seed)
        runner.cleanup(job)

    assert checks[9]["ok"], checks[9]["detail"]  # every screen opens, the contact form too
    said = " ".join(i["what"] for i in checks[9]["attention"])
    assert "Mobile twice" in said and "After mobile" in said
    assert left["Mobile twice"] and not left["Mobile twice (before the upgrade)"]

    assert checks[14]["ok"] is False
    stops = {i["what"].split('"')[1]: i["stops"] for i in checks[14]["attention"]}
    for name in ("Mobile check", "Mobile changed"):
        assert stops[name], stops
    assert {"Clean mobile", "With a mobile", "Call me"} <= set(stops), stops
    assert all("mobile" in i["detail"] and i["where"] for i in checks[14]["attention"])
