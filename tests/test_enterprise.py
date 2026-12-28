"""An Enterprise backup in, Community out: the pipeline, the doors, the code it gathers."""

import io
import json
import zipfile
from pathlib import Path

import pytest
from engine_fakes import install
from fake_docker import FakeDocker, has
from fastapi.testclient import TestClient

from odoo_open_migrate import backup_dump
from odoo_open_migrate.__main__ import main
from odoo_open_migrate.backup import Refused
from odoo_open_migrate.community import code, coverage, plan, steps
from odoo_open_migrate.community.coverage import App, table
from odoo_open_migrate.compare import Compare
from odoo_open_migrate.compare_enterprise import came_along, went_along
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.modules import community_modules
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
    found = backup_dump.enterprise(path, {"base"})
    assert found.modules == ["helpdesk", "web_enterprise"]  # not a vendor's, not uninstalled
    assert found.needs == {"x_quote": ["helpdesk"]}


def test_a_dump_without_the_dependency_table_is_refused(tmp_path):
    path = tmp_path / "b.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("dump.sql", enterprise_dump_without_dependencies())
    with pytest.raises(Refused) as exc:
        backup_dump.enterprise(path, {"base"})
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
        handover = client.post(f"/api/jobs/{job.id}/handover?mode=test").json()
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
    for name in ("left_behind.zip", "result-test.zip"):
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


def module(repo, name, depends=(), python=(), auto=False):
    folder = repo / name
    (folder / "tests").mkdir(parents=True)
    (folder / "tests" / "__init__.py").write_text("")
    manifest = {"name": name, "version": "19.0.1.0.0", "depends": list(depends)}
    manifest["auto_install"] = auto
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


OURS = "https://github.com/pantalytics/odoo-open-x"


@pytest.mark.parametrize(
    ("installed", "found"),
    [
        (set(), ["pan_x_stock"]),  # what comes with another one is there too
        ({"repair"}, ["pan_x_repair", "pan_x_stock"]),
        ({"sale", "repair", "loyalty"}, ["pan_x_loyalty", "pan_x_repair", "pan_x_stock"]),
        ({"pan_x_repair", "repair"}, ["pan_x_stock"]),  # it has that one, with its own code
    ],
)
def test_our_module_beside_one_of_communitys(tmp_path, installed, found):
    ours, oca = tmp_path / "ours", tmp_path / "oca"
    module(ours, "pan_x", ["sale", "oca_y"])
    module(ours, "pan_x_stock", ["pan_x", "stock"], auto=True)
    module(ours, "pan_x_repair", ["pan_x_stock", "repair"], auto=True)
    module(ours, "pan_x_loyalty", ["pan_x", "loyalty", "hr"], auto=["pan_x", "loyalty"])
    module(ours, "pan_x_apart", ["pan_x", "repair"])
    module(oca, "oca_y", ["stock"])
    module(oca, "oca_y_repair", ["repair"], auto=True)
    repos = {OURS: ("c1", ours), "https://github.com/OCA/y": ("c2", oca)}
    assert sorted(code.beside(["pan_x"], repos, installed)) == found
    assert "pan_x_stock" not in code.beside(["pan_x"], repos, installed, {"pan_x_stock"})
    assert code.beside([], repos, installed) == []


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
    to_come = {m for a in upcoming()["apps"].values() for m in a["install"]}
    assert set(plan.LOADS.values()) <= installed | to_come


def upcoming():
    data = Path(coverage.__file__).parents[1] / "data"
    return json.loads((data / "enterprise_next.json").read_text())


def test_an_app_to_come_counts_once_its_code_is_there():
    next_ = {
        "apps": {
            "voip": {"install": ["pan_phone"], "repos": ["https://oca/t"], "note": "new"},
            "both": {"install": ["pan_phone", "pan_gone"], "repos": [], "note": "new"},
        }
    }
    home = "https://ours/phone"
    ours, pins = {"pan_phone": home}, {home, "https://oca/t"}
    assert coverage.arrived(next_, ours, pins) == {
        "voip": {"install": ["pan_phone"], "repos": [home, "https://oca/t"], "note": "new"}
    }
    assert coverage.arrived(next_, {}, pins) == {}  # not ours yet
    assert coverage.arrived(next_, ours, {home}) == {}  # not everything has a pin
    assert coverage.arrived(next_, ours, {"https://oca/t"}) == {}


def test_the_apps_to_come_are_whole():
    keys = {"app", "verdict", "install", "repos", "note"}
    for key, entry in upcoming()["apps"].items():
        assert set(entry) == keys and entry["install"], key
        assert entry["note"].endswith(".") and "\u2014" not in entry["note"], key
        assert all("/OCA/" in url for url in entry["repos"]), key  # ours is named by ours.json
        assert key in table()["apps"] or key in upcoming()["modules"].values(), key


# -- the checks ----------------------------------------------------------------------


class Sides:
    """Answers checks 1 and 5's questions from {side: ({model: its modules}, {module: needs})}."""

    def __init__(self, sides, opened=("pan_helpdesk",)):
        self.sides, self.opened = sides, opened

    def query(self, job_dir, db, sql, limit=0, timeout_ms=0):
        owners, needs = self.sides[db]
        if "AS needs" in sql:
            return [{"name": m, "needs": n} for m, on in needs.items() for n in on]
        if "FROM ir_model m LEFT JOIN" in sql:
            pairs = [(m, x) for m, names in owners.items() for x in names or [None]]
            return [{"model": m, "module": x} for m, x in pairs]
        return self.rows(db, sql)

    def settled(self, job_dir):
        return {"installed": [{"name": m} for m in self.opened]}


HELPDESK_REF = (
    {
        "res.partner": ["base", "x_quote"],
        "helpdesk.ticket": ["helpdesk", "x_quote"],
        "x.quote": ["x_quote", "x_quote_more"],
        "x_custom": [],
    },
    {"helpdesk": ["base"], "x_quote": ["helpdesk"], "x_quote_more": ["x_quote"]},
)


def test_what_hangs_on_enterprises_models_is_not_counted(tmp_path):
    """The customer's app that needed Enterprise was left out: its model went too."""
    work = {"res.partner": ["base"], "helpdesk.mgmt.ticket": ["pan_helpdesk"], "x_custom": []}
    runner = Sides({"ref": HELPDESK_REF, "work": (work, {"pan_helpdesk": ["base"]})})
    cmp = Compare(runner, tmp_path, ["helpdesk"])
    assert "NOT IN ('helpdesk.ticket', 'x.quote')" in cmp.on_both("ref", "res_model")
    assert "NOT IN ('helpdesk.mgmt.ticket')" in cmp.on_both("work", "res_model")
    assert Compare(runner, tmp_path).on_both("ref", "res_model") == ""


@pytest.mark.parametrize("needs", ["base", "pan_helpdesk"])
def test_an_app_kept_with_new_code_is_compared_on_both_sides(tmp_path, needs):
    """Its messages and files must be there after the run, whatever its new code needs."""
    work = (
        {
            "res.partner": ["base"],
            "helpdesk.mgmt.ticket": ["pan_helpdesk", "x_quote"],
            "x.quote": ["x_quote"],
            "x_custom": [],
        },
        {"pan_helpdesk": ["base"], "x_quote": [needs]},
    )
    cmp = Compare(Sides({"ref": HELPDESK_REF, "work": work}), tmp_path, ["helpdesk"])
    assert cmp.one_side("ref") == {"helpdesk.ticket"}
    assert "x.quote" not in cmp.one_side("work")


def test_a_model_an_open_app_has_under_enterprises_name_is_on_neither_side(tmp_path):
    """The old rows were set aside and made again, some with other ids: not one by one."""
    work = ({"res.partner": ["base"], "helpdesk.ticket": ["pan_helpdesk"]}, {})
    cmp = Compare(Sides({"ref": HELPDESK_REF, "work": work}), tmp_path, ["helpdesk"])
    assert "helpdesk.ticket" in cmp.one_side("ref") and "helpdesk.ticket" in cmp.one_side("work")


def test_a_lost_file_of_an_app_kept_with_new_code_fails_check_5(tmp_path):
    class Files(Sides):
        def rows(self, db, sql):
            if "pg_class" in sql:
                return [{"t": "ir_attachment", "r": 1}]
            left_out = "'x.quote'" in sql.split("NOT IN (")[-1]
            here = db == "ref" and not left_out  # the one file is on an x.quote, gone in work
            if "GROUP BY 1" in sql:
                return [{"b": 0, "n": 1, "h": "a"}] if here else []
            return [{"id": 7, "c": "a"}] if here else []

    work = ({"res.partner": ["base"], "x.quote": ["x_quote"]}, {"x_quote": ["base"]})
    result = Compare(
        Files({"ref": HELPDESK_REF, "work": work}), tmp_path, ["helpdesk"]
    ).attachments()
    assert result["ok"] is False and "1 missing: ids 7" in result["detail"]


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
    class Runner(Sides):
        def rows(self, db, sql):
            assert "t.id IN (7, 9)" in sql and "m.model IN ('helpdesk.ticket')" in sql
            return [{"id": 7}]

    ticket = ({"helpdesk.ticket": ["helpdesk"]}, {})
    opened = ({"helpdesk.ticket": ["pan_helpdesk"]}, {})
    c = Compare(Runner({"ref": ticket, "work": opened}), tmp_path, ["helpdesk"])
    # An automation and the versions of its code too: check 14 names the automation itself.
    for model in ("mail.alias", "base.automation", "ir.actions.server.history"):
        assert went_along(c, model, {7, 9}) == {7}
    assert went_along(c, "res.partner", {7, 9}) == set()
    # So did the model of a worksheet's design, with who may see it.
    assert went_along(c, "ir.model.access", {7, 9}) == {7}
    assert came_along(c, "mail.alias", {7, 9}) == {7}
    assert went_along(Compare(c.runner, tmp_path), "mail.alias", {7, 9}) == set()


# -- Odoo's own list -------------------------------------------------------------------


@pytest.mark.parametrize(
    "series, name",
    [
        ("16.0", "account_peppol"),
        ("16.0", "payment_worldline"),
        ("16.0", "account_add_gln"),
        ("16.0", "hw_l10n_eg_eta"),  # dropped within the version
        ("17.0", "payment_ogone"),
        ("17.0", "l10n_mr"),
        ("17.0", "website_sale_mrp"),
        ("17.0", "account_peppol_response"),
        ("17.0", "l10n_it_xml_export"),  # went to Enterprise within the version
        ("18.0", "l10n_sk_peppol"),
        ("18.0", "l10n_pl_edi_batch"),
        ("19.0", "l10n_id_pajakio"),
    ],
)
def test_a_module_openupgrade_does_not_list_is_not_enterprises(tmp_path, series, name):
    path = tmp_path / "b.zip"
    path.write_bytes(enterprise_zip(series, (*MODULES, (9, name, *MODULES[0][2:]))))
    found = backup_dump.enterprise(path, community_modules(series))
    assert found.modules == ["helpdesk", "web_enterprise"]


def test_a_module_that_went_to_enterprise_is_enterprises_when_it_says_so():
    community = community_modules("17.0")
    theirs = backup_dump._enterprise("l10n_it_xml_export", "OEEL-1", "Odoo S.A.", community)
    assert theirs is True


@pytest.mark.parametrize("extra", [(), ((9, "equity", "installed", "LGPL-3", "Odoo S.A."),)])
def test_the_command_line_judges_as_the_server(pipeline, tmp_path, capsys, extra):
    """`equity`: LGPL-3, by Odoo, in no Community."""
    path = tmp_path / "b.zip"
    path.write_bytes(enterprise_zip("19.0", (*MODULES, *extra)))
    main(["check", str(path), "--json"])
    said = json.loads(capsys.readouterr().out)
    job = pipeline.upload("b.zip", path.read_bytes())
    theirs = set(job.report["enterprise"]["modules"])
    assert ("equity" in theirs) is bool(extra)
    left = {"base", "x_quote", "vendor_app", "account_payment_term"}
    assert {m["module"] for m in said["modules"]} == left  # nor Studio's
    assert said["edition"] == job.edition


def test_the_command_line_says_community_without_an_enterprise_app(tmp_path, capsys):
    path = tmp_path / "b.zip"
    path.write_bytes(enterprise_zip("19.0", (MODULES[0],)))
    assert main(["check", str(path), "--json"]) == 0
    said = json.loads(capsys.readouterr().out)
    assert (said["edition"], said["path"]) == ("community", "same_version")
    path.write_bytes(enterprise_zip("15.0", (MODULES[0],)))  # no list to judge it by
    assert main(["check", str(path), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["path"] == "too_old"
