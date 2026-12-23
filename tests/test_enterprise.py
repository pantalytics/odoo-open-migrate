"""Enterprise becomes Community: which modules go, the hop, and what is said about it.

Made-up data only; the real run is tests/integration/test_docker_convert.py.
"""

import io
import json
import zipfile

import pytest
from engine_fakes import MANIFEST
from fake_docker import fix, sql_of
from test_backup_dump import dump_sql
from test_compare import FakeRunner as Answers

from odoo_open_migrate import enterprise
from odoo_open_migrate.backup import Refused
from odoo_open_migrate.backup_dump import read_licences
from odoo_open_migrate.compare import Compare
from odoo_open_migrate.compare_enterprise import left_behind, went_along
from odoo_open_migrate.enterprise import Installed, find
from odoo_open_migrate.job import App, JobStore, PipelineError
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner import RunError, convert
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.stops import hop_words

COLUMNS = ["id", "name", "state", "latest_version", "author", "license"]
ROWS = [
    ("1", "base", "Odoo S.A.", "LGPL-3"),
    ("2", "account", "Odoo S.A.", "LGPL-3"),
    ("3", "web_enterprise", "Odoo S.A.", "OEEL-1"),
    ("4", "sale_subscription", "Somebody / Odoo", "OEEL-1"),
    ("5", "equity", "Odoo S.A.", "LGPL-3"),
    ("6", "studio_customization", "Demo Company", "OEEL-1"),
    ("7", "web_responsive", "Odoo Community Association (OCA)", "LGPL-3"),
    ("8", "x_rental", "Demo Company", "OPL-1"),
]
DEPENDS = [("2", "base"), ("3", "base"), ("8", "sale_subscription"), ("8", "account")]
LEAVING = ["equity", "sale_subscription", "web_enterprise"]


def enterprise_zip(version="19.0", *, depends=DEPENDS) -> bytes:
    rows = [
        {"id": i, "name": n, "state": "installed", "latest_version": f"{version}.1.0"}
        | {"author": a, "license": li}
        for i, n, a, li in ROWS
    ]
    dump = dump_sql(rows, columns=COLUMNS)
    if depends is not None:
        dump += "COPY public.ir_module_module_dependency (id, name, module_id) FROM stdin;\n"
        dump += "".join(f"{n}\t{name}\t{m}\n" for n, (m, name) in enumerate(depends))
        dump += "\\.\n"
    manifest = MANIFEST | {
        "version": f"{version}+e",
        "major_version": version,
        "version_info": [int(version[:2]), 0, 0, "final", 0, "e"],
        "modules": {n: f"{version}.1.0" for _, n, _, _ in ROWS},
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("dump.sql", dump)
        zf.writestr("filestore/ab/ab12", b"x")
    return buf.getvalue()


def rental_zip(depends: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        manifest = {"name": "Rental", "version": "19.0.1.0", "depends": depends}
        zf.writestr("x_rental/__manifest__.py", repr(manifest))
    return buf.getvalue()


@pytest.fixture
def p(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "odoo_open_migrate.modules.pypi_releases",
        lambda name: ["19.0.1.0.0"] if name == "web_responsive" else [],
    )
    monkeypatch.setattr("odoo_open_migrate.oca.fetch", lambda folder, app, target: placed(folder))
    return Pipeline(JobStore(tmp_path / "jobs"), FakeRunner())


def placed(folder):
    (folder / "code" / "web_responsive" / "web_responsive").mkdir(parents=True)


def test_the_licence_says_what_is_enterprise(tmp_path):
    path = tmp_path / "b.zip"
    path.write_bytes(enterprise_zip())
    found = find(read_licences(path), {"base", "account"})
    assert found.modules == LEAVING
    assert found.needed_by == {"x_rental": ["sale_subscription"]}


def test_a_dump_without_its_dependency_table_is_refused(tmp_path):
    path = tmp_path / "b.zip"
    path.write_bytes(enterprise_zip(depends=None))
    with pytest.raises(Refused) as exc:
        read_licences(path)
    assert exc.value.reason == "dump_unreadable"


@pytest.mark.parametrize("author", ["Odoo S.A.", "Odoo SA", "odoo", "Odoo S.A"])
def test_odoo_itself(author):
    assert find([Installed("equity", author, "LGPL-3")], set()).modules == ["equity"]


@pytest.mark.parametrize("author", ["Odoo Community Association (OCA)", "Demo Odoo Partner", ""])
def test_not_odoo_itself(author):
    assert find([Installed("x_app", author, "LGPL-3")], set()).modules == []


def test_an_enterprise_backup_runs_to_a_community_one(p):
    job = p.upload("acme.zip", enterprise_zip())
    assert (job.state, job.edition, job.converts) == ("uploaded", "enterprise", True)
    assert job.report["enterprise"]["modules"] == LEAVING
    assert p.view(job.id)["targets"] == ["19.0"]
    job = p.set_target(job.id, "19.0")
    assert job.hops == ["19.0 to 19.0"]
    assert [(a.module, a.state) for a in job.apps] == [
        ("web_responsive", "found"),
        ("x_rental", "needs_code"),
    ]
    assert job.apps[1].detail == enterprise.depends_detail(["sale_subscription"])
    p.add_code(job.id, "x_rental", leave_out=True)
    p.start(job.id)
    job = p.wait(job.id)
    assert job.state == "done", job.error
    assert job.result_edition == "community"
    assert ("hop", "19.0 to 19.0", 1) in p.runner.calls
    log = p.read_log(job.id, "19.0 to 19.0")
    assert all(f"{m} out" in log for m in LEAVING)
    assert job.report["enterprise"]["left_behind"] == []


def test_code_that_needs_enterprise_is_refused(p):
    job = p.set_target(p.upload("acme.zip", enterprise_zip()).id, "19.0")
    with pytest.raises(PipelineError) as exc:
        p.add_code(job.id, "x_rental", zip_data=rental_zip(["account", "sale_subscription"]))
    assert (exc.value.reason, exc.value.status) == ("needs_enterprise", 422)
    job = p.store.get(job.id)
    assert job.state == "needs_code" and "sale_subscription" in job.apps[1].detail
    assert not (p.job_dir(job.id) / "code" / "x_rental").exists()
    assert p.add_code(job.id, "x_rental", zip_data=rental_zip(["account"])).state == "ready"


def test_the_result_is_never_enterprise(p):
    job = p.upload("acme.zip", enterprise_zip())
    with pytest.raises(PipelineError) as exc:
        p.set_target(job.id, "19.0", "enterprise")
    assert exc.value.reason == "edition_change_not_yet"
    assert p.set_target(job.id, "19.0", "community").state == "needs_code"


def test_enterprise_below_the_newest_is_not_taken_yet(p):
    job = p.upload("acme.zip", enterprise_zip("18.0"))
    assert (job.state, job.error.reason) == ("failed", "enterprise_not_yet")


def test_the_words_of_the_conversion():
    assert hop_words("19.0 to 19.0") == "Enterprise to Community"
    assert hop_words("18.0 to 19.0") == "Odoo 18 to 19"


# -- the hop --------------------------------------------------------------------------


def test_the_hop_takes_the_modules_out_then_loads_the_rest(docker, runner, job, tmp_path):
    docker.on(lambda cmd, inp: "<> 'uninstalled'" in (sql_of(cmd, inp) or ""), stdout="0\n")
    addons = tmp_path / "addons"
    addons.mkdir()
    pre = [fix("uninstall", "x_rental", fid="p1"), fix("sql", "UPDATE a SET b = 1;", fid="p2")]
    result = runner.hop(job, ("19.0", "19.0"), pre, [], [addons], True, tuple(LEAVING))
    assert result.ok, result.error_tail
    shell, load = (c for c in docker.calls if "/usr/bin/odoo" in c["cmd"])
    assert "shell" in shell["cmd"]
    assert "gone = ['equity', 'sale_subscription', 'web_enterprise', 'x_rental']" in shell["input"]
    # The old code of the customer's apps is not here, and the new one is for afterwards.
    assert not any("/mnt/addons/0" in a for a in shell["cmd"])
    assert "--update=all" in load["cmd"] and any("/mnt/addons/0" in a for a in load["cmd"])
    assert not any("openupgrade" in a for a in load["cmd"])
    log = result.log.read_text()
    assert log.index("pre fix p2") < log.index("enterprise out") < log.index("load as community")


def test_the_hop_fails_when_a_module_stays(docker, runner, job):
    docker.on(lambda cmd, inp: "<> 'uninstalled'" in (sql_of(cmd, inp) or ""), stdout="2\n")
    result = runner.hop(job, ("19.0", "19.0"), [], [], [], False, tuple(LEAVING))
    assert not result.ok and "could not be taken out" in result.error_tail


def test_the_script_is_python_and_names_modules_only():
    compile(convert.script(LEAVING), "script", "exec")
    with pytest.raises(ValueError):
        convert.script(["x'); drop"])


def test_furniture_goes_and_a_record_stays():
    assert enterprise.goes("ir.ui.view") and enterprise.goes("mail.template")
    assert not any(enterprise.goes(m) for m in ("sale.order", "res.partner", "product.product"))


# -- the checks and the report --------------------------------------------------------


def dead(rows):
    return {("ref", ("m.state = 'base'",)): [{"model": m} for m in rows]}


def test_left_behind_names_models_and_counts(tmp_path):
    r = Answers(
        dead(["helpdesk.ticket", "helpdesk.stage"])
        | {
            ("ref", ("FROM ir_model WHERE transient",)): [
                {"model": "helpdesk.ticket"},
                {"model": "helpdesk.stage"},
            ],
            ("ref", ("pg_class",)): [{"t": "helpdesk_ticket"}, {"t": "helpdesk_stage"}],
            ("ref", ("AS name FROM ir_model",)): [
                {"model": "helpdesk.ticket", "name": "Ticket"},
                {"model": "helpdesk.stage", "name": "Stage"},
            ],
            ("ref", ('FROM "helpdesk_ticket"',)): [{"n": 12}],
            ("ref", ('FROM "helpdesk_stage"',)): [{"n": 0}],
        }
    )
    assert left_behind(Compare(r, tmp_path, ("helpdesk",))) == [
        {"model": "helpdesk.ticket", "name": "Ticket", "records": 12}
    ]


def test_check1_leaves_out_what_hung_on_a_model_that_left(tmp_path):
    r = Answers(dead(["helpdesk.ticket"]))
    c = Compare(r, tmp_path, ("helpdesk",))
    c._attached["ref"] = {"mail_message": "model"}
    where = c.customers("ref", "mail.message")
    assert "coalesce(t.model, '') NOT IN ('helpdesk.ticket')" in where
    # A record an Enterprise module loaded and that stays counts as the customer's.
    assert "AND NOT (d.module IN ('helpdesk') AND NOT (d.model LIKE 'ir.%'" in where
    assert "helpdesk" not in Compare(r, tmp_path).customers("ref", "mail.message")


def test_check8_does_not_miss_a_module_that_had_to_go(tmp_path):
    r = Answers(
        {
            ("ref", ("ir_module_module WHERE",)): [{"name": "base"}, {"name": "helpdesk"}],
            ("work", ("name, state",)): [
                {"name": "base", "state": "installed"},
                {"name": "helpdesk", "state": "uninstalled"},
            ],
        }
    )
    assert not Compare(r, tmp_path).modules()["ok"]
    assert Compare(r, tmp_path, ("helpdesk",)).modules()["ok"]


def test_a_report_that_cannot_be_read_does_not_fail_the_job(p, monkeypatch):
    def broken(*_args, **_kw):
        raise RunError("query_timeout", "too long")

    monkeypatch.setattr("odoo_open_migrate.compare_enterprise.left_behind", broken)
    job = p.set_target(p.upload("acme.zip", enterprise_zip()).id, "19.0")
    p.add_code(job.id, "x_rental", leave_out=True)
    p.start(job.id)
    job = p.wait(job.id)
    assert job.state == "done" and "left_behind" not in job.report["enterprise"]


def test_refuse_code_leaves_a_community_job_alone(tmp_path):
    enterprise.refuse_code(tmp_path, App(module="x_app", kind="other", state="found"), ())


def test_check1_explains_a_row_that_cannot_be_without_enterprise(tmp_path):
    r = Answers(
        dead(["helpdesk.ticket"])
        | {("ref", ("t.id IN (7, 9)", "m.model IN ('helpdesk.ticket')")): [{"id": 7}]}
    )
    c = Compare(r, tmp_path, ("helpdesk",))
    assert went_along(c, "mail.alias", {7, 9}) == {7}
    assert went_along(c, "res.partner", {7, 9}) == set()
    assert went_along(Compare(r, tmp_path), "mail.alias", {7, 9}) == set()
