"""Odoo's own views a person changed and the hops wrote back (editedviews.py)."""

import re
import zipfile

import pytest
from engine_fakes import backup_zip
from test_screens import job as screen_job
from test_screens import pytestmark as needs_node
from test_screens import render

from odoo_open_migrate import editedviews
from odoo_open_migrate.job import JobStore, PipelineError
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner import RunError
from odoo_open_migrate.runner.fake import FakeRunner

FORM, KEPT, GONE, PERHAPS = 11, 12, 13, 14
REF = {
    FORM: ("res.partner.form", "res.partner", "base", {"en_US": "<form>old</form>"}),
    KEPT: ("Mail layout", "", "digest", {"en_US": "<t>kept</t>"}),
    PERHAPS: ("sale.list", "sale.order", "sale", {"en_US": "<list>old</list>"}),
    GONE: ("title/form", "res.partner.title", "base", {"en_US": "<a/>", "nl_NL": "<b/>"}),
}
WORK = {FORM: "<form>new</form>", KEPT: "<t>kept</t>", PERHAPS: "<list>new</list>"}


class Runner(FakeRunner):
    broken = False

    def query(self, job_dir, db, sql, limit=50, *args, **kwargs):
        if sql == editedviews.EDITED:
            if self.broken:
                raise RunError("query_too_big", "more than fits")
            return [
                {"id": i, "name": n, "model": m, "app": a, "h": t["en_US"], "marked": i != PERHAPS}
                for i, (n, m, a, t) in REF.items()
            ]
        if sql == editedviews.NOW:
            assert db == "work"
            return [{"id": i, "h": h} for i, h in WORK.items()]
        if "arch_db AS arch" in sql:
            assert db == "ref"
            ids = [int(i) for i in re.findall(r"\d+", sql.split(" IN ")[1])]
            assert len(ids) <= limit
            return [{"id": i, "arch": REF[i][3]} for i in ids]
        return super().query(job_dir, db, sql, limit, *args, **kwargs)


def run(tmp_path, runner, version="18.0"):
    p = Pipeline(JobStore(tmp_path / "jobs"), runner, None)
    data = backup_zip(version=version, major_version=version, modules={"base": f"{version}.1.3"})
    job = p.upload("a.zip", data)
    p.set_target(job.id, "19.0")
    p.start(job.id)
    return p, p.wait(job.id)


def test_the_report_names_each_view_and_the_zip_has_its_old_text(tmp_path):
    p, job = run(tmp_path, Runner())
    said = job.report["community"]
    assert said["views"] == [
        {"id": FORM, "model": "res.partner", "what": "put back to the standard view",
         "app": "base", "name": "res.partner.form"},
        {"id": GONE, "model": "res.partner.title", "what": "not in the new Odoo",
         "app": "base", "name": "title/form"},
        {"id": PERHAPS, "model": "sale.order", "app": "sale", "name": "sale.list",
         "what": "may have been changed by hand, is the standard view now"},
    ]  # fmt: skip
    path = p.left_behind(job.id)
    assert said["left_behind"] == {"size": path.stat().st_size}
    with zipfile.ZipFile(path) as zf:
        texts = {n: zf.read(n).decode() for n in zf.namelist()}
    assert texts == {
        "views/11-res.partner-res.partner.form.xml": (
            "<!-- base: put back to the standard view -->\n<form>old</form>"
        ),
        "views/13-res.partner.title-title_form.xml": "<!-- base: not in the new Odoo -->\n<a/>",
        "views/13-res.partner.title-title_form.nl_NL.xml": "<b/>",
        "views/14-sale.order-sale.list.xml": (
            "<!-- sale: may have been changed by hand, is the standard view now -->\n"
            "<list>old</list>"
        ),
    }


def test_nothing_changed_by_hand_leaves_no_zip(tmp_path):
    p, job = run(tmp_path, FakeRunner())
    assert job.report["community"] == {"views": [], "left_behind": None}
    with pytest.raises(PipelineError, match="nothing that stayed behind"):
        p.left_behind(job.id)


def test_a_backup_on_the_target_already_keeps_its_views(tmp_path):
    _p, job = run(tmp_path, Runner(), version="19.0")
    assert "community" not in job.report


def test_when_nobody_could_look_the_report_says_that(tmp_path):
    runner = Runner()
    runner.broken = True
    _p, job = run(tmp_path, runner)
    assert job.report["community"]["views_unknown"] == "query_too_big"
    assert job.state in ("done", "needs_review")


def test_many_views_are_read_in_parts(tmp_path, monkeypatch):
    monkeypatch.setattr(editedviews, "BATCH", 1)
    p, job = run(tmp_path, Runner())
    assert len(zipfile.ZipFile(p.left_behind(job.id)).namelist()) == 4


@needs_node
def test_the_done_screen_names_them():
    view = {"id": 1, "model": "res.partner", "app": "base", "name": "res.partner.form",
            "what": "put back to the standard view"}  # fmt: skip
    community = {"views": [view], "left_behind": {"size": 9}}
    shown = render(screen_job(state="done", report={"checks": [], "community": community}))[0]
    assert "1 changed view is not as it was" in shown["text"]
    assert "base: res.partner.form" in shown["text"]
    assert "Download other data" in shown["text"]
    unknown = {"views": [], "left_behind": None, "views_unknown": "query_failed"}
    shown = render(screen_job(state="done", report={"checks": [], "community": unknown}))[0]
    assert "Changed views not compared" in shown["text"]
