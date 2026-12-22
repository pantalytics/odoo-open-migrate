"""`serve --fake` end to end, with nothing patched: what a first-time visitor runs."""

import logging

from engine_fakes import backup_zip

from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner.fake import FakeRunner


def run(tmp_path, runner):
    p = Pipeline(JobStore(tmp_path / "jobs"), runner, None)
    modules = {"base": "18.0.1.3", "account": "18.0.1.3"}
    job = p.upload("a.zip", backup_zip(version="18.0", major_version="18.0", modules=modules))
    p.set_target(job.id, "19.0")
    p.start(job.id)
    return p.wait(job.id)


def test_a_fake_run_reaches_done_with_every_check(tmp_path):
    job = run(tmp_path, FakeRunner())
    assert job.state == "done", job.error
    assert [c["n"] for c in job.report["checks"]][:10] == list(range(1, 11))


def test_an_unexpected_stop_logs_where_and_not_what(tmp_path, caplog):
    class Broken(FakeRunner):
        def query(self, *a, **k):
            raise KeyError("a customer's value")

    with caplog.at_level(logging.ERROR):
        job = run(tmp_path, Broken())
    assert job.error.reason == "worker_error"
    assert "KeyError at test_fake_run.py:" in caplog.text
    assert "a customer's value" not in caplog.text
