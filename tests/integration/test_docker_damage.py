"""Damage a customer would notice, made by hand in an upgraded database: a check must fail.

One 18.0 backup with a customer's records on forty apps (tests/fixtures/filled/customer*.py) goes
to 19.0 once. First every check that compares must pass on it: a check that also fails on a
good result proves nothing below. Then each change of damages.py is made on a fresh copy of the
result, one at a time, and the check named there must fail.

    OOM_DOCKER=1 pytest -m docker tests/integration/test_docker_damage.py

About 12 minutes for the backup and the hop, then some 10 seconds per change.
"""

import os
import secrets
from pathlib import Path

import pytest
from damages import DAMAGES

from odoo_open_migrate.community import steps
from odoo_open_migrate.compare import Compare
from odoo_open_migrate.runner.community import script
from odoo_open_migrate.runner.docker import DockerRunner

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="set OOM_DOCKER=1 to run"),
]

FILLED = Path(__file__).resolve().parents[1] / "fixtures" / "filled"
HOPS = ["18.0 to 19.0"]


class Once(DockerRunner):
    """The source does not change, so what was asked of it is asked once."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.said = {}

    def query(self, job_dir, db, sql, *args, **kw):
        if db != "ref":
            return super().query(job_dir, db, sql, *args, **kw)
        if sql not in self.said:
            self.said[sql] = super().query(job_dir, db, sql, *args, **kw)
        return [dict(r) for r in self.said[sql]]


@pytest.fixture(scope="module")
def upgraded(tmp_path_factory):
    """(runner, job): `ref` as it was, `work` upgraded, `clean` a copy of that."""
    runner = Once(runtime=os.environ.get("OOM_JOB_RUNTIME", ""))
    base, tag = tmp_path_factory.mktemp("damage"), secrets.token_hex(3)
    seed, job = base / f"seed{tag}", base / f"job{tag}"
    seed.mkdir()
    job.mkdir()
    apps = (FILLED / "apps.txt").read_text().split()
    try:
        parts = [(FILLED / f).read_text() for f in ("customer.py", "customer_more.py")]
        text = script("\n".join(parts))
        runner.make_demo(seed, "18.0", [*apps, "hr_contract"], text)
        log = (seed / "logs" / "demo-18.0.log").read_text()
        assert "FILLED failed []" in log, log[-3000:]
        runner.pack(seed, base / "filled.zip", "18.0")
        runner.cleanup(seed)
        runner.restore(job, base / "filled.zip")
        result = runner.hop(job, steps.versions(HOPS)[0].split(" to "), [], [], [])
        assert result.ok, result.error_tail
        runner.psql(job, "postgres", "ALTER DATABASE work RENAME TO clean", reason="x")
        yield runner, job
    finally:
        runner.cleanup(seed)
        runner.cleanup(job)


def fresh(runner, job):
    for sql in (
        "DROP DATABASE IF EXISTS work WITH (FORCE)",
        "CREATE DATABASE work OWNER odoo TEMPLATE clean STRATEGY FILE_COPY",
    ):
        runner.psql(job, "postgres", sql, reason="x", single=False)


def result_of(runner, job, n: int) -> dict:
    cmp = Compare(runner, job, hops=HOPS)
    return {1: cmp.records, 5: cmp.attachments, 6: cmp.users, 13: cmp.values}[n]()


@pytest.mark.parametrize("n", [1, 5, 6, 13])
def test_a_good_result_passes(upgraded, n):
    fresh(*upgraded)
    result = result_of(*upgraded, n)
    assert result["ok"], result["detail"]


@pytest.mark.parametrize("name", DAMAGES)
def test_damage_is_seen(upgraded, name):
    runner, job = upgraded
    n, sql = DAMAGES[name]
    fresh(runner, job)
    change = sql if sql.startswith("SELECT") else f"{sql} RETURNING 1"
    changed = runner.owner_psql(job, "work", change, reason="x")
    assert changed.strip(), "nothing was changed: the filled backup has no such record"
    result = result_of(runner, job, n)
    assert result["ok"] is False, f"{name} went unseen: {result['detail']}"
