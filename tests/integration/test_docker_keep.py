"""Records with an app's xml id that a customer made their own, 18.0 to 19.0.

Odoo deletes at the end of an update what a module no longer ships (docs/spikes/shipped_records.md).
Each record of made_own.py is used in one way only, so each way is proved by itself.

    OOM_DOCKER=1 pytest -m docker tests/integration/test_docker_keep.py
"""

import os
import re
import secrets
from pathlib import Path

import pytest

from odoo_open_migrate.compare import Compare
from odoo_open_migrate.runner.community import script
from odoo_open_migrate.runner.docker import DockerRunner

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="set OOM_DOCKER=1 to run"),
]
CUSTOMER = (Path(__file__).resolve().parents[1] / "fixtures" / "filled" / "made_own.py").read_text()


def test_what_a_customer_uses_stays(tmp_path):
    runner = DockerRunner(runtime=os.environ.get("OOM_JOB_RUNTIME", ""))
    tag = secrets.token_hex(3)
    seed, job = tmp_path / f"seed{tag}", tmp_path / f"job{tag}"
    seed.mkdir()
    job.mkdir()
    try:
        apps = ["contacts", "calendar", "sale_management", "project", "hr"]
        runner.make_demo(seed, "18.0", apps, script(CUSTOMER))
        log = (seed / "logs" / "demo-18.0.log").read_text()
        assert "OWN done" in log, log[-3000:]
        ways = re.findall(r"^OWN (\S+) (\S+) (\d+)$", log, re.M)
        assert len(ways) >= 35
        runner.pack(seed, tmp_path / "own.zip", "18.0")
        runner.cleanup(seed)
        runner.restore(job, tmp_path / "own.zip")
        result = runner.hop(job, ["18.0", "19.0"], [], [], [])
        assert result.ok, result.error_tail

        def there(table, record):
            sql = f"SELECT count(*) FROM {table} WHERE id = {int(record)}"
            return runner.owner_psql(job, "work", sql, reason="x").strip() == "1"

        gone = [f"{table} {way}" for table, way, record in ways if not there(table, record)]
        assert gone == ["res_country_state gone_never_touched", "mail_template gone_never_touched"]
        look = Compare(runner, job, hops=["18.0 to 19.0"]).values()
        assert look["ok"], look["detail"]
        [said] = [a["detail"] for a in look["attention"] if "demo and standard" in a["what"]]
        assert "of res.country.state (" in said and "Mail gone_never_touched" in said
        assert "res.partner (" not in said and "of res.users (default)" in said

        # An app that is left out: a contact it brought stays.
        contact = next(record for table, _way, record in ways if table == "res_partner")
        sql = (
            "INSERT INTO ir_model_data (module, name, model, res_id, noupdate) "
            f"VALUES ('privacy_lookup', 'their_contact', 'res.partner', {contact}, false)"
        )
        runner.owner_psql(job, "work", sql, reason="x")
        with (job / "logs" / "out.log").open("w") as fh:
            image = runner.image("odoo:19.0")
            assert runner._uninstall(job, "privacy_lookup", image, [], fh)
        assert there("res_partner", contact)
    finally:
        runner.cleanup(seed)
        runner.cleanup(job)
