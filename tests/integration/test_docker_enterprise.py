"""An Enterprise backup becomes Community, for real (docs/spikes/enterprise_to_community.md).

    OOM_DOCKER=1 pytest -m docker tests/integration/test_docker_enterprise.py

makes a backup on stand-in modules (tests/fixtures/enterprise_stub) and looks at everything
that did not come along: about ten minutes. OOM_STUB_SERIES takes another version than 19.0.

There is no Enterprise code or data in this repository, so a real backup comes from
outside: a demo database made with a licensed Enterprise checkout, zipped by Odoo, in
OOM_ENTERPRISE_ZIP. Without it that test is skipped.
"""

import csv
import io
import json
import os
import sys
import time
import zipfile
from pathlib import Path

import pytest

from odoo_open_migrate import backup
from odoo_open_migrate.community import plan as plan_mod
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner.docker import DockerRunner

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import try_enterprise

ZIP = os.environ.get("OOM_ENTERPRISE_ZIP", "")
SERIES = os.environ.get("OOM_STUB_SERIES", "19.0")
pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="needs OOM_DOCKER=1"),
]


@pytest.mark.skipif(not ZIP, reason="needs OOM_ENTERPRISE_ZIP")
def test_enterprise_becomes_community(tmp_path):
    p = Pipeline(JobStore(tmp_path / "jobs"), DockerRunner(cache_dir=tmp_path / "cache"))
    with Path(ZIP).open("rb") as fh:
        job = p.upload("demo.zip", fh)
    job = p.set_target(job.id, "19.0")
    assert job.state == "ready", [a for a in job.apps if a.state == "needs_code"]
    while p.view(job.id)["checking"]:
        time.sleep(1)
    p.start(job.id)
    job = p.wait(job.id, 3600)
    assert job.state == "done", job.error
    checks = {c["n"]: c for c in job.report["checks"]}
    assert all(checks[n]["ok"] for n in (*range(1, 10), 13, 14)), [
        c for c in checks.values() if not c["ok"]
    ]
    assert job.report["community"]["installed"] and job.report["community"]["tables"]
    assert p.left_behind(job.id).stat().st_size
    result = backup.read(p.result(job.id))
    assert (result.edition, result.series) == ("community", "19.0")
    assert not set(p.enterprise_modules(job)) & set(result.modules)
    with zipfile.ZipFile(p.result(job.id)) as zf:
        assert not json.loads(zf.read("manifest.json"))["version"].endswith("+e")


def rows(zf, name):
    """A CSV of the export as a list of dicts."""
    text = io.TextIOWrapper(zf.open(name), "utf-8-sig", newline="")
    return list(csv.DictReader(text))


def table(dump, name):
    """A table of a plain dump.sql as a list of dicts, values as COPY writes them."""
    head, _, rest = dump.partition(f"\nCOPY public.{name} (")[2].partition(") FROM stdin;\n")
    cols = [c.strip().strip('"') for c in head.split(",")]
    lines = rest.partition("\\.\n")[0].replace("\\\\", "\\").split("\n")[:-1]
    return [dict(zip(cols, line.split("\t"), strict=True)) for line in lines]


@pytest.fixture(scope="module")
def done(tmp_path_factory):
    """The stand-ins' backup through the pipeline without an open app: all of their data has
    to be in the zip of what stayed behind."""
    tmp = tmp_path_factory.mktemp("stub")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(plan_mod, "plan", lambda modules: plan_mod.Plan([], [], []))
        runner = DockerRunner(cache_dir=tmp / "cache")
        zipped = try_enterprise.make(runner, tmp / "make", SERIES)
        p = Pipeline(JobStore(tmp / "jobs"), runner)
        with zipped.open("rb") as fh:
            job = p.upload(zipped.name, fh)
        job = p.set_target(job.id, "19.0")
        for app in job.apps:
            job = p.add_code(job.id, app.module, leave_out=True)
        while p.view(job.id)["checking"]:
            time.sleep(1)
        p.start(job.id)
        job = p.wait(job.id, 3600)
        assert job.state == "done", job.error
        with zipfile.ZipFile(p.result(job.id)) as zf:
            dump = zf.read("dump.sql").decode()
        with zipfile.ZipFile(p.left_behind(job.id)) as zf:
            assert zf.testzip() is None
            yield job.report["community"], zf, dump


def test_every_file_is_in_the_export(done):
    report, zf, dump = done
    index = rows(zf, "files.csv")
    of = {(r["field"], r["name"]): r for r in index if r["model"] == "helpdesk.ticket"}

    def body(row):
        assert row["what"] == "file"
        return zf.read(row["path"])

    photos = [r for r in index if r["name"] == "photo.txt"]
    assert sorted(body(r) for r in photos) == [b"another photo", b"photo"]  # two of one name
    assert body(of["", "in the database.txt"]) == b"kept in a row"
    image = next(r for r in index if r["field"] == "photo")
    assert body(image).startswith(b"\x89PNG") and "/photo/" in image["path"]
    badge = next(r for r in index if r["model"] == "res.partner")
    assert badge["field"] == "support_badge" and body(badge) == b"badge 7"
    link = of["", "Manual"]
    assert (link["what"], link["path"]) == ("link", "")
    assert link["url"] == "https://example.com/manual"
    tickets = rows(zf, "data/helpdesk_ticket.csv")  # a column of the table itself
    signed = [t["signature"] for t in tickets if t["signature"]]
    assert [zf.read(path) for path in signed] == [b"signed by hand"]
    assert (report["links"], report["files_missing"]) == (1, 0)
    assert report["files"] == len([n for n in zf.namelist() if n.startswith("files/")])
    assert len(zf.namelist()) == len(set(zf.namelist()))
    assert not [a for a in table(dump, "ir_attachment") if a["res_model"].startswith("oom:")]


def test_chatter_field_changes_and_ratings_are_in_the_export(done):
    report, zf, dump = done
    messages = rows(zf, "data/messages.csv")
    assert report["messages"] == len(messages)
    assert any("First answer" in m["body"] for m in messages)
    empty = {m["id"] for m in messages if not m["body"]}
    changes = rows(zf, "data/mail_tracking_value.csv")
    stage = [c for c in changes if c["field_name"] == "stage_id"]
    assert [(c["old_value_char"], c["new_value_char"]) for c in stage] == [("New", "Solved")]
    assert {c["mail_message_id"] for c in stage} <= empty
    (rating,) = rows(zf, "data/ratings.csv")
    assert (rating["res_model"], rating["feedback"]) == ("helpdesk.ticket", "Quick help")
    assert report["ratings"] == 1
    assert not [m for m in table(dump, "mail_message") if m["model"].startswith("oom:")]


def test_views_edited_by_hand_are_kept_or_in_the_export(done):
    """The update of every module writes Odoo's own views again."""
    report, zf, dump = done
    views = {v["name"]: v for v in table(dump, "ir_ui_view")}
    said = {(v["model"], v["what"]) for v in report["views"]}
    old = {n: zf.read(n).decode() for n in zf.namelist() if n.startswith("views/")}
    if SERIES == "19.0":
        assert "Ask finance first" in views["res.country.form"]["arch_db"]
        assert not [n for n in old if "res.country.form" in n]
        assert ("res.partner", "adjusted") in said  # it had a field of Enterprise
        ids = {(r["module"], r["name"]): r["res_id"] for r in table(dump, "ir_model_data")}
        by_id = {v["id"]: v for v in table(dump, "ir_ui_view")}  # two are called res.partner.list
        contacts = json.loads(by_id[ids["base", "view_partner_tree"]]["arch_db"])["en_US"]
        assert "support_level" not in contacts and 'name="ref"' in contacts
    else:
        assert "Ask finance first" not in views["res.country.form"]["arch_db"]
        assert ("res.country", "put back to the standard view") in said
        assert [t for n, t in old.items() if "Ask finance first" in t]
    assert [t for t in old.values() if "support_level" in t]
    # One view of the customer's that does not fit takes no other with it.
    fits, partly = views["Studio: a view that fits"], views["Studio: partner"]
    assert fits["active"] == partly["active"] == "t"
    assert "x_studio_ticket" not in partly["arch_db"] and "x_studio_region" in partly["arch_db"]
    assert not [n for n in old if "a_view_that_fits" in n or "a view that fits" in n]


def test_a_menu_enterprise_moved_is_back_in_its_place(done):
    """Why an Enterprise backup of 19.0 gets an update of every module (open_apps)."""
    _report, _zf, dump = done
    ids = {
        r["name"]: r["res_id"]
        for r in table(dump, "ir_model_data")
        if (r["module"], r["model"]) == ("project", "ir.ui.menu")
    }
    menus = {m["id"]: m for m in table(dump, "ir_ui_menu")}
    assert menus[ids["menu_projects"]]["parent_id"] == ids["menu_main_pm"]


def test_the_counts_of_what_has_no_place_are_reported(done):
    report, _zf, _dump = done
    notes = {n["what"]: n["n"] for n in report["notes"]}
    assert notes["edited:ir.ui.menu"] == 1 and notes["followers"] >= 1


def test_an_export_template_goes_with_its_app_unless_a_person_changed_it(done):
    _report, _zf, dump = done
    names = {r["name"] for r in table(dump, "ir_exports")}
    assert "Support contacts" in names and "Support levels" not in names
    assert "email" in {r["name"] for r in table(dump, "ir_exports_line")}
