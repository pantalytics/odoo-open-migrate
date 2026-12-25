"""Odoo's container is killed in the middle of a run, from outside, and the job still gets there.

A 17.0 database takes two hops. While the second one runs, `docker kill` takes Odoo away, as an
operator or the kernel out of memory would. The job stops as `container_killed`, a retry goes
back to the snapshot of that hop alone, and the job ends `done`.

    OOM_DOCKER=1 pytest -m docker -s tests/integration/test_docker_killed.py   (five minutes)
"""

import os
import secrets
import subprocess
import threading
import time

import pytest

from odoo_open_migrate import backup
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.resultsteps import problems
from odoo_open_migrate.runner.docker import DockerRunner

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="set OOM_DOCKER=1 to run"),
]
FIRST, SECOND = "17.0 to 18.0", "18.0 to 19.0"
MARK = "env['res.partner'].create({'name': 'Test Customer BV'})\nenv.cr.commit()\n"
FOUND = "SELECT id FROM res_partner WHERE name = 'Test Customer BV'"


def kill_once(pipeline, job_id, hop, killed):
    """Kill the job's Odoo container the first time there is one while `hop` runs."""
    name = pipeline.runner.names(pipeline.job_dir(job_id))["odoo"]
    while pipeline.store.get(job_id).state == "running":
        if pipeline.store.get(job_id).hop == hop:
            time.sleep(5)  # into the update, not at its door
            done = subprocess.run(["docker", "kill", name], capture_output=True)
            if done.returncode == 0:
                killed.append(name)
                return
        time.sleep(0.5)


def test_a_killed_container_costs_one_hop_and_not_the_job(tmp_path):
    runner = DockerRunner(runtime=os.environ.get("OOM_JOB_RUNTIME", ""))
    seed, source = tmp_path / f"seed{secrets.token_hex(3)}", tmp_path / "killed-17.zip"
    seed.mkdir()
    try:
        runner.make_demo(seed, "17.0", ["contacts"], script=MARK)
        runner.pack(seed, source, "17.0")
    finally:
        runner.cleanup(seed)
    pipeline = Pipeline(JobStore(tmp_path / "jobs"), runner)
    job = pipeline.upload(source.name, source.read_bytes())
    job = pipeline.set_target(job.id, "19.0")
    while pipeline.view(job.id)["checking"]:
        time.sleep(1)
    try:
        pipeline.start(job.id)
        killed: list[str] = []
        watch = threading.Thread(target=kill_once, args=(pipeline, job.id, SECOND, killed))
        watch.start()
        job = pipeline.wait(job.id, timeout=1800)
        watch.join()
        assert killed, "the hop ended before anything was killed"
        assert (job.state, job.error.reason) == ("failed", "container_killed"), job.error
        assert (job.done_hops, pipeline.view(job.id)["retryable"]) == ([FIRST], True)

        assert pipeline.retry(job.id).state == "running"
        job = pipeline.wait(job.id, timeout=1800)
        assert job.state == "done", (job.error, problems(job.report.get("checks", [])))
        assert [h["hop"] for h in job.report["hops"] if h["ok"]] == [FIRST, SECOND]
        assert {c["n"]: c["ok"] for c in job.report["checks"] if c["ok"] is False} == {}
        result = pipeline.result(job.id)
        assert backup.read(result).series == "19.0"
        look = tmp_path / f"look{secrets.token_hex(3)}"
        look.mkdir()
        try:
            runner.restore(look, result)
            assert len(runner.query(look, "ref", FOUND)) == 1
        finally:
            runner.cleanup(look)
    finally:
        runner.cleanup(pipeline.job_dir(job.id))
