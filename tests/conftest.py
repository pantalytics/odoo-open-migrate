import json
import subprocess
import zipfile
from pathlib import Path

import pytest
from fake_docker import FakeDocker, has

from odoo_open_migrate.runner.docker import DockerRunner

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def make_zip(tmp_path):
    """Build a backup zip shaped like Odoo's: dump.sql, filestore/, manifest.json."""

    def make(manifest="community_16_covered.json", *, dump=True, filestore=True, raw=None):
        path = tmp_path / "backup.zip"
        with zipfile.ZipFile(path, "w") as zf:
            if manifest is not None:
                body = raw if raw is not None else (FIXTURES / manifest).read_text()
                zf.writestr("manifest.json", body)
            if dump:
                zf.writestr("dump.sql", "-- demo\n")
            if filestore:
                zf.writestr("filestore/ab/ab12", b"x")
        return path

    return make


@pytest.fixture
def manifest():
    def load(name):
        return json.loads((FIXTURES / name).read_text())

    return load


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "async_check: leave the check after upload in the background"
    )


@pytest.fixture(autouse=True)
def checked_uploads(request, monkeypatch):
    """An upload returns once its check (checksteps.py) is done, so a test can start the job
    at once; tests marked `async_check` see the check run in the background as it does."""
    if request.node.get_closest_marker("async_check"):
        return
    from odoo_open_migrate.pipeline import Pipeline

    finish = Pipeline.finish_upload

    def finish_and_wait(self, job_id, *args, **kwargs):
        job = finish(self, job_id, *args, **kwargs)
        return self.wait_check(job.id)

    monkeypatch.setattr(Pipeline, "finish_upload", finish_and_wait)


@pytest.fixture
def docker(monkeypatch):
    fake = FakeDocker()
    fake.on(has("inspect", "-f"), stdout="true\n")  # the job's PostgreSQL runs
    monkeypatch.setattr(subprocess, "run", fake.run)
    return fake


@pytest.fixture
def runner(tmp_path, monkeypatch):
    r = DockerRunner(cache_dir=tmp_path / "cache")
    monkeypatch.setattr(r, "openupgrade", lambda a, b: tmp_path / "ou")
    monkeypatch.setattr(r, "openupgradelib", lambda: tmp_path / "oulib")
    return r


@pytest.fixture
def job(tmp_path):
    folder = tmp_path / "abc123"
    folder.mkdir()
    return folder
