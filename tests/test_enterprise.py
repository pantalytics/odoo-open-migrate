"""An Enterprise backup in, Community out: the pipeline, the doors, the code it gathers."""

import io
import json
import zipfile
from pathlib import Path
from typing import ClassVar

import pytest
from engine_fakes import install
from fake_docker import FakeDocker, has
from fastapi.testclient import TestClient

from odoo_open_migrate import backup_dump
from odoo_open_migrate.backup import Refused
from odoo_open_migrate.community import code, plan, steps
from odoo_open_migrate.community.coverage import App, table
from odoo_open_migrate.compare import Compare
from odoo_open_migrate.compare_enterprise import came_along, went_along
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline, PipelineError
from odoo_open_migrate.runner import RunError
from odoo_open_migrate.runner.docker import DockerRunner
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.server.api import create_app

MODULES = (
    # id, name, state, license, author
    (1, "base", "installed", "LGPL-3", "Odoo S.A."),
    (2, "web_enterprise", "installed", "OEEL-1", "Odoo S.A."),
    (3, "helpdesk", "installed", "OEEL-1", "Odoo S.A., others"),
    (4, "sign", "uninstalled", "OEEL-1", "Odoo S.A."),
    (5, "x_quote", "installed", "LGPL-3", "Acme"),
    (6, "vendor_app", "installed", "OEEL-1", "A vendor"),
    (8, "account_payment_term", "installed", "OEEL-1", "Odoo S.A."),  # Community's own
    (7, "studio_customization", "installed", "LGPL-3", "Odoo"),
)
NEEDS = ((3, "web_enterprise"), (5, "helpdesk"), (6, "base"), (5, "base"))


def enterprise_zip(series="19.0", modules=MODULES) -> bytes:
    lines = ["COPY public.ir_module_module (id, name, state, license, author) FROM stdin;"]
    lines += ["\t".join(map(str, row)) for row in modules] + ["\\."]
    lines += ["COPY public.ir_module_module_dependency (id, name, module_id) FROM stdin;"]
    lines += [f"{i}\t{name}\t{module}" for i, (module, name) in enumerate(NEEDS)] + ["\\."]
    names = {m[1]: f"{series}.1.0" for m in modules if m[2] == "installed"}
    manifest = {
        "odoo_dump": "1",
        "db_name": "demo",
        "version": f"{series}+e",
        "version_info": [int(series[:2]), 0, 0, "final", 0, "e"],
        "major_version": series,
        "modules": names,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("dump.sql", "\n".join(lines) + "\n")
        zf.writestr("filestore/ab/ab12", b"x")
    return buf.getvalue()


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    install(monkeypatch)
    apps = [
        App("Helpdesk", "replaced", ("pan_helpdesk",), ("https://x/y",), "Note.", ("helpdesk",))
    ]
    monkeypatch.setattr(plan.coverage, "look_up", lambda modules: apps)
    return Pipeline(JobStore(tmp_path / "jobs"), FakeRunner())


def ready(pipeline, series="19.0"):
    job = pipeline.set_target(pipeline.upload("acme.zip", enterprise_zip(series)).id, "19.0")
    for app in job.apps:
        if app.state == "needs_code":
            job = pipeline.add_code(job.id, app.module, leave_out=True)
    return job


def test_the_dump_says_what_is_enterprise(tmp_path):
    path = tmp_path / "b.zip"
    path.write_bytes(enterprise_zip())
    found = backup_dump.enterprise(path)
    assert found.modules == ["helpdesk", "web_enterprise"]  # not a vendor's, not uninstalled
    assert found.needs == {"x_quote": ["helpdesk"]}


def test_a_dump_without_the_dependency_table_is_refused(tmp_path):
    path = tmp_path / "b.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("dump.sql", enterprise_dump_without_dependencies())
    with pytest.raises(Refused) as exc:
        backup_dump.enterprise(path)
    assert exc.value.reason == "dump_unreadable"


def enterprise_dump_without_dependencies() -> str:
    with zipfile.ZipFile(io.BytesIO(enterprise_zip())) as zf:
        return zf.read("dump.sql").decode().split("COPY public.ir_module_module_dep")[0]


def test_19_enterprise_has_two_steps_and_no_version_hop(pipeline):
    job = pipeline.upload("acme.zip", enterprise_zip())
    assert (job.state, job.edition) == ("uploaded", "enterprise")
    job = pipeline.set_target(job.id, "19.0")
    assert job.hops == [steps.STRIP, steps.OPEN_APPS]
    assert [a.module for a in job.apps] == ["x_quote"]  # neither Enterprise's nor Studio's
    assert "helpdesk" in job.apps[0].detail
    assert job.report["community"]["apps"][0]["app"] == "Helpdesk"


def test_18_enterprise_has_them_around_the_hops(pipeline):
    assert ready(pipeline, "18.0").hops == [steps.STRIP, "18.0 to 19.0", steps.OPEN_APPS]


def test_an_enterprise_build_without_an_enterprise_app_is_community(pipeline):
    plain = tuple(m for m in MODULES if m[3] != "OEEL-1")
    job = pipeline.upload("acme.zip", enterprise_zip("18.0", plain))
    assert (job.state, job.edition) == ("uploaded", "community")
    assert pipeline.set_target(job.id, "19.0").hops == ["18.0 to 19.0"]
    job = pipeline.upload("acme.zip", enterprise_zip("19.0", plain))
    assert (job.state, job.edition) == ("uploaded", "community")
    assert pipeline.set_target(job.id, "19.0").hops == [steps.SAME_VERSION]


def test_an_enterprise_backup_goes_to_the_last_version_only(pipeline):
    job = pipeline.upload("acme.zip", enterprise_zip("17.0"))
    with pytest.raises(PipelineError) as exc:
        pipeline.set_target(job.id, "18.0")
    assert exc.value.reason == "target_unsupported"
    with pytest.raises(PipelineError) as exc:
        pipeline.set_target(job.id, "19.0", "enterprise")
    assert exc.value.reason == "edition_change_not_yet"


def test_the_run_and_the_zip_of_what_stayed_behind(pipeline):
    job = ready(pipeline, "18.0")
    pipeline.start(job.id)
    job = pipeline.wait(job.id)
    assert job.state == "done", job.error
    ran = [c for c in pipeline.runner.calls if c[0] in ("strip", "open_apps")]
    assert ran == [("strip", "18.0"), ("open_apps", "19.0")]
    assert job.report["community"]["left_behind"]["size"] > 0
    with TestClient(create_app(pipeline)) as client:
        got = client.get(f"/api/jobs/{job.id}/left-behind")
        assert got.status_code == 200 and got.content[:2] == b"PK"
        assert "acme-not-in-odoo19.zip" in got.headers["content-disposition"]
        handover = client.post(f"/api/jobs/{job.id}/handover").json()
        assert handover["edition"] == "community"
        other = client.get(handover["left_behind"]["url"].split("testserver", 1)[-1])
        assert other.content == got.content
        whole = client.get(handover["url"].split("testserver", 1)[-1])
        assert whole.content != got.content


def test_left_behind_is_for_a_done_enterprise_job(pipeline):
    job = ready(pipeline)
    with pytest.raises(PipelineError) as exc:
        pipeline.left_behind(job.id)
    assert exc.value.reason == "wrong_state"


@pytest.mark.parametrize("kind", ["symlink", "folder"])
def test_only_a_regular_file_is_served_or_reported(pipeline, tmp_path, kind):
    """A link in a job's folder could point to any file of the server."""
    job = ready(pipeline)
    pipeline.start(job.id)
    job = pipeline.wait(job.id)
    assert job.state == "done", job.error
    secret = tmp_path / "secret"
    secret.write_text("of the server")
    for name in ("left_behind.zip", "result.zip"):
        path = pipeline.job_dir(job.id) / name
        path.unlink()
        path.symlink_to(secret) if kind == "symlink" else path.mkdir()
    for get, reason in ((pipeline.left_behind, "no_left_behind"), (pipeline.result, "no_result")):
        with pytest.raises(PipelineError) as exc:
            get(job.id)
        assert exc.value.reason == reason
    pipeline._community_done(job)
    assert job.report["community"]["left_behind"] is None
    with TestClient(create_app(pipeline)) as client:
        for door in ("left-behind", "result"):
            assert client.get(f"/api/jobs/{job.id}/{door}").status_code == 404


# -- the code ------------------------------------------------------------------------


def test_a_broken_install_of_packages_does_not_block_the_next(tmp_path, monkeypatch):
    """What pip left may be the image's user's and stay; another folder is taken."""
    fake = FakeDocker()
    monkeypatch.setattr("subprocess.run", fake.run)
    monkeypatch.setattr("shutil.rmtree", lambda *a, **k: None)  # not ours to remove
    runner = DockerRunner(cache_dir=tmp_path / "cache")
    folders = []

    def pip(cmd, _input):
        folders.append(Path(cmd[cmd.index("-v") + 1].removesuffix(":/out")))
        (folders[-1] / "half").touch()
        return ""

    fake.on(has("pip"), 1, pip)
    with pytest.raises(RunError) as exc:
        runner._packages("odoo:19.0", ["ofxparse==0.21"])
    assert exc.value.reason == "open_app_fetch_failed"
    fake.on(has("pip"), 0, pip)
    mount = runner._packages("odoo:19.0", ["ofxparse==0.21"])
    dest = Path(mount[1].removesuffix(":/python:ro"))
    assert dest.is_dir() and folders[0] != folders[1]
    calls = len(fake.calls)
    assert runner._packages("odoo:19.0", ["ofxparse==0.21"]) == mount and len(fake.calls) == calls


def test_two_jobs_that_install_the_same_packages(tmp_path, monkeypatch):
    fake = FakeDocker()
    monkeypatch.setattr("subprocess.run", fake.run)
    runner = DockerRunner(cache_dir=tmp_path / "cache")

    def pip(cmd, _input):
        tmp = Path(cmd[cmd.index("-v") + 1].removesuffix(":/out"))
        dest = tmp.with_name(tmp.name.rsplit("-", 1)[0].removeprefix("."))
        dest.mkdir()  # the other job was first
        (dest / "whole").touch()
        return ""

    fake.on(has("pip"), 0, pip)
    dest = Path(runner._packages("odoo:19.0", ["a==1"])[1].removesuffix(":/python:ro"))
    assert (dest / "whole").exists() and [p.name for p in dest.parent.iterdir()] == [dest.name]


def module(repo, name, depends=(), python=()):
    folder = repo / name
    (folder / "tests").mkdir(parents=True)
    (folder / "tests" / "__init__.py").write_text("")
    manifest = {"name": name, "version": "19.0.1.0.0", "depends": list(depends)}
    manifest["external_dependencies"] = {"python": list(python)}
    (folder / "__manifest__.py").write_text(repr(manifest))


def test_gather_takes_only_what_is_needed(tmp_path):
    module(tmp_path / "a", "pan_x", ["base", "oca_y"], ["cssselect>=1"])
    module(tmp_path / "a", "auto_everything", ["base"])
    module(tmp_path / "b", "oca_y", ["mail"], ["lxml"])
    repos = {"https://a": ("c1", tmp_path / "a"), "https://b": ("c2", tmp_path / "b")}
    found, python = code.gather(["pan_x"], repos, {"base", "mail"}, tmp_path / "out")
    assert [(m.name, m.repo, m.commit) for m in found] == [
        ("oca_y", "https://b", "c2"),
        ("pan_x", "https://a", "c1"),
    ]
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["oca_y", "pan_x"]
    assert not (tmp_path / "out" / "pan_x" / "tests").exists()
    assert python == [f"cssselect=={code.pins()['pip']['cssselect']}"]  # lxml is in the image


def test_gather_names_what_is_missing(tmp_path):
    module(tmp_path / "a", "pan_x", ["gone"])
    with pytest.raises(RunError) as exc:
        code.gather(["pan_x"], {"https://a": ("c1", tmp_path / "a")}, set(), tmp_path / "out")
    assert exc.value.reason == "open_app_missing" and "gone" in exc.value.detail


def test_a_package_without_a_pin_is_refused():
    with pytest.raises(RunError) as exc:
        code.packages({"left-pad"})
    assert exc.value.reason == "open_app_missing"


def test_every_repository_is_pinned_and_every_load_has_its_app():
    apps = table()["apps"].values()
    pinned = code.pins()["repos"]
    assert {u for a in apps for u in a["repos"]} == set(pinned)
    assert all(len(c) == 40 for c in pinned.values())
    installed = {m for a in apps for m in a["install"]}
    assert set(plan.LOADS.values()) <= installed


# -- the checks ----------------------------------------------------------------------


def test_what_hangs_on_enterprises_models_is_not_counted(tmp_path):
    class Runner:
        seen: ClassVar[list] = []

        def query(self, job_dir, db, sql, limit=0, timeout_ms=0):
            self.seen.append((db, sql))
            return [{"model": "helpdesk.ticket" if db == "ref" else "helpdesk.mgmt.ticket"}]

        def settled(self, job_dir):
            return {"installed": [{"name": "pan_helpdesk"}]}

    cmp = Compare(Runner(), tmp_path, ["helpdesk"])
    assert "NOT IN ('helpdesk.ticket')" in cmp.on_both("ref", "res_model")
    assert "NOT IN ('helpdesk.mgmt.ticket')" in cmp.on_both("work", "res_model")
    assert "IN ('helpdesk')" in Runner.seen[0][1] and "IN ('pan_helpdesk')" in Runner.seen[1][1]
    assert Compare(Runner(), tmp_path).on_both("ref", "res_model") == ""


@pytest.mark.parametrize(
    "name, license_, author, theirs",
    [
        ("equity", "LGPL-3", "Odoo S.A.", True),  # by Odoo, in no Community: ships with it only
        ("account", "LGPL-3", "Odoo S.A.", False),
        ("theme_x", "LGPL-3", "Odoo S.A.", False),  # its code is just not in the image
        ("web_responsive", "LGPL-3", "Odoo Community Association (OCA)", False),
        ("some_app", "OEEL-1", "Somebody / Odoo", True),
        ("helpdesk", "OEEL-1", "A partner", True),  # in our table of Enterprise's modules
        ("acme_app", "OEEL-1", "Acme", False),
        ("studio_customization", "OEEL-1", "Odoo S.A.", False),
        ("account_payment_term", "OEEL-1", "Odoo S.A.", False),
    ],
)
def test_which_module_is_enterprises(name, license_, author, theirs):
    assert backup_dump._enterprise(name, license_, author, {"base", "account"}) is theirs


def test_rows_that_stood_on_enterprise_went_with_it(tmp_path):
    class Runner:
        def query(self, job_dir, db, sql, limit, timeout_ms):
            if "bool_and" in sql:
                return [{"model": "helpdesk.ticket"}]
            assert "t.id IN (7, 9)" in sql and "m.model IN ('helpdesk.ticket')" in sql
            return [{"id": 7}]

        def settled(self, job_dir):
            return {}

    c = Compare(Runner(), tmp_path, ["helpdesk"])
    assert went_along(c, "mail.alias", {7, 9}) == {7}
    assert went_along(c, "res.partner", {7, 9}) == set()
    assert came_along(c, "mail.alias", {7, 9}) == {7}
    assert went_along(Compare(Runner(), tmp_path), "mail.alias", {7, 9}) == set()
