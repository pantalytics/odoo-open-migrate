"""A Community backup on the target already: a job without a version hop."""

import json
import zipfile

import pytest
from engine_fakes import backup_zip, install, module_zip
from fake_docker import has, sql_of

from odoo_open_migrate.community import steps
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline, PipelineError
from odoo_open_migrate.recipe import Fix
from odoo_open_migrate.runner.docker import DockerRunner
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.stops import hop_words

ON_19 = {"version": "19.0", "major_version": "19.0", "version_info": [19, 0, 0, "final", 0, ""]}


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    install(monkeypatch)
    return Pipeline(JobStore(tmp_path / "jobs"), FakeRunner())


# -- the job --------------------------------------------------------------------------


def test_the_job_has_one_step_and_no_version_hop(pipeline):
    job = pipeline.upload("acme.zip", backup_zip(**ON_19))
    assert (job.state, job.error) == ("uploaded", None)
    assert pipeline.view(job.id)["targets"] == ["19.0"]
    job = pipeline.set_target(job.id, "19.0")
    assert job.hops == [steps.SAME_VERSION]
    assert steps.versions(job.hops) == []
    assert hop_words(steps.SAME_VERSION) == "Loading the database"


def test_no_other_version_can_be_picked(pipeline):
    job = pipeline.upload("acme.zip", backup_zip(**ON_19))
    with pytest.raises(PipelineError) as exc:
        pipeline.set_target(job.id, "18.0")
    assert exc.value.reason == "target_unsupported"
    older = pipeline.upload("b.zip", backup_zip(version="18.0", major_version="18.0"))
    assert pipeline.view(older.id)["targets"] == ["19.0"]
    with pytest.raises(PipelineError):  # its own version is no target, as before
        pipeline.set_target(older.id, "18.0")


def test_apps_need_their_code_as_on_every_route(pipeline):
    job = pipeline.upload("acme.zip", backup_zip(**ON_19))
    job = pipeline.set_target(job.id, "19.0")
    assert job.state == "needs_code"
    with pytest.raises(PipelineError) as exc:
        pipeline.start(job.id)
    assert exc.value.reason == "wrong_state"
    pipeline.add_code(job.id, "x_custom_quote", zip_data=module_zip("x_custom_quote"))
    pipeline.add_code(job.id, "x_theme", leave_out=True)
    pipeline.start(job.id)
    job = pipeline.wait(job.id)
    assert job.state == "done", job.error
    ran = [c for c in pipeline.runner.calls if c[0] not in ("cleanup", "query")]
    assert ran == [
        ("restore",),
        ("snapshot", 0),
        ("same_version", "19.0", ["web_responsive", "x_custom_quote"], ["x_theme"]),
        ("copies", "19.0", ["web_responsive", "x_custom_quote"]),
        ("pack", "19.0"),
        ("pack", "19.0"),
    ]
    assert job.report["hops"][0]["hop"] == steps.SAME_VERSION and job.report["hops"][0]["ok"]
    assert job.report["checks"] and "community" not in job.report
    assert job.report["result"]["test"]["sha256"] and job.report["result"]["live"]["sha256"]
    with zipfile.ZipFile(pipeline.result(job.id)) as zf:
        assert json.loads(zf.read("manifest.json"))["major_version"] == "19.0"


def test_the_filestore_is_still_needed(pipeline, tmp_path):
    path = tmp_path / "bare.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps(ON_19 | {"modules": {"base": "19.0.1.3"}}))
        zf.writestr("dump.sql", "-- demo\n")
    job = pipeline.upload("bare.zip", path.read_bytes())
    assert (job.state, job.error.reason) == ("failed", "no_filestore")


def test_the_dump_is_checked_after_upload_as_on_every_route(pipeline, tmp_path):
    path = tmp_path / "bad.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps(ON_19 | {"modules": {"base": "19.0.1.3"}}))
        zf.writestr("dump.sql", "\\! true\n")
        zf.writestr("filestore/ab/ab12", b"x")
    job = pipeline.upload("bad.zip", path.read_bytes())
    job = pipeline.wait_check(job.id)
    assert (job.state, job.error.reason) == ("failed", "dump_meta_command")


# -- the runner -----------------------------------------------------------------------


def installed(docker, *names):
    docker.on(lambda cmd, inp: "json_agg" in (sql_of(cmd, inp) or ""), stdout=json.dumps([*names]))


def states(docker, *answers):
    left = iter(answers)
    docker.on(
        lambda cmd, inp: "SELECT state" in (sql_of(cmd, inp) or ""), stdout=lambda *_: next(left)
    )


def step(docker, tmp_path, *names, pre=()):
    docker.on(has("--entrypoint", "ls"), stdout="base\nsale\n")
    job = tmp_path / "j1"
    job.mkdir()
    folders = []
    for name in names:
        folder = job / "code" / name
        (folder / name).mkdir(parents=True)
        folders.append(folder)
    runner = DockerRunner(cache_dir=tmp_path / "cache")
    return runner.same_version(job, "19.0", list(pre), [], folders)


def test_only_apps_with_new_code_are_updated(docker, tmp_path):
    """`--update=all` would write Odoo's own data over what the customer changed in it."""
    installed(docker, "base", "x_quote")
    states(docker, "installed\n")
    result = step(docker, tmp_path, "x_quote")
    assert result.ok, result.log.read_text()
    (run,) = docker.odoo_runs()
    assert "--update=x_quote" in run["cmd"] and "--stop-after-init" in run["cmd"]
    assert "--smtp=127.0.0.1" in run["cmd"]
    assert any(a.startswith("--addons-path=") and a.endswith("/mnt/addons/0") for a in run["cmd"])


def test_without_apps_the_database_is_loaded_and_nothing_updated(docker, tmp_path):
    installed(docker, "base", "sale")
    assert step(docker, tmp_path).ok
    (run,) = docker.odoo_runs()
    assert not [a for a in run["cmd"] if a.startswith(("--update", "--init"))]


def test_an_installed_app_without_code_stops_the_step_by_name(docker, tmp_path):
    """Odoo itself only logs it and starts without the app."""
    installed(docker, "base", "x_quote")
    result = step(docker, tmp_path)
    assert not result.ok and "no code for: x_quote" in result.error_tail
    assert not docker.odoo_runs()


def test_an_app_left_out_goes_first_and_without_the_new_code(docker, tmp_path):
    """New code has fields the database has no column for until its app is updated: with it
    on the path the uninstall reads a column that is not there."""
    installed(docker, "base", "x_quote")
    states(docker, "installed\n", "uninstalled\n", "installed\n")
    out = Fix(steps.SAME_VERSION, "pre", "uninstall", "x_gone", "Left out.", approved=True)
    result = step(docker, tmp_path, "x_quote", pre=[out])
    assert result.ok, result.log.read_text()
    uninstall, load = (r["cmd"] for r in docker.odoo_runs())
    assert "shell" in uninstall and not [a for a in uninstall if "/mnt/addons" in a]
    assert "--update=x_quote" in load
