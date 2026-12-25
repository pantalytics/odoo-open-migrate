"""The end of a job: a test copy or going live, and a check that failed (resultsteps.py)."""

import hashlib

import pytest
from engine_fakes import backup_zip
from fastapi.testclient import TestClient
from test_fake_run import run
from test_identity import tool

from odoo_open_migrate import compare
from odoo_open_migrate.job import JobStore, PipelineError
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.server.api import create_app


class TwoResults(FakeRunner):
    """The zip says which of the two it is."""

    def copies(self, job_dir, live_zip, test_zip, version, addons):
        said = super().copies(job_dir, live_zip, test_zip, version, addons)
        live_zip.write_bytes(b"as at the customer")
        test_zip.write_bytes(b"sends nothing")
        return said


@pytest.fixture
def pipeline(tmp_path):
    job = run(tmp_path, TwoResults())
    p = Pipeline(JobStore(tmp_path / "jobs"), TwoResults(), None)
    p.id = job.id
    return p


@pytest.fixture
def client(pipeline):
    with TestClient(create_app(pipeline), base_url="http://127.0.0.1:8070") as c:
        yield c


def test_one_run_ends_in_a_test_copy_and_one_to_go_live_with(client, pipeline):
    url = f"/api/jobs/{pipeline.id}/result"
    assert client.get(url).content == b"sends nothing"  # nothing said: what cannot do harm
    test, live = (client.get(url, params={"mode": m}) for m in ("test", "live"))
    assert (test.content, live.content) == (b"sends nothing", b"as at the customer")
    assert "a-odoo19-test.zip" in test.headers["content-disposition"]
    assert "a-odoo19-live.zip" in live.headers["content-disposition"]
    r = client.get(url, params={"mode": "both"})
    assert (r.status_code, r.json()["reason"]) == (422, "bad_mode")


def test_the_report_says_what_starts_again_when_it_goes_live(pipeline):
    result = pipeline.store.get(pipeline.id).report["result"]
    assert result["live"]["starts"]["scheduled_actions"] == 12
    assert "starts" not in result["test"]
    assert result["test"]["sha256"] == hashlib.sha256(b"sends nothing").hexdigest()


def test_a_program_that_builds_a_server_says_which_one(client, pipeline):
    url = f"/api/jobs/{pipeline.id}/handover"
    r = client.post(url)
    assert (r.status_code, r.json()["reason"]) == (422, "mode_needed")
    said = tool(client, "", "migrate_handover", job=pipeline.id)
    assert said["isError"] and "mode_needed" in said["content"][0]["text"]
    for mode, data in (("test", b"sends nothing"), ("live", b"as at the customer")):
        link = client.post(url, params={"mode": mode}).json()
        assert (link["mode"], client.get(link["url"]).content) == (mode, data)
        assert bool(link["starts"]) == (mode == "live")


def test_a_failed_check_is_a_state_of_its_own_and_names_what_failed(tmp_path, monkeypatch):
    bad = {"n": 2, "name": "Trial balance", "ok": False, "detail": "2 months differ"}
    slow = {"n": 5, "name": "Attachments", "ok": None, "detail": "check_timeout"}
    later = {"n": 9, "name": "Every view renders", "ok": None, "detail": "not run in v1"}
    monkeypatch.setattr(compare, "quality", lambda *_a, **_k: [bad, slow, later])
    job = run(tmp_path, FakeRunner())
    assert job.state == "needs_review"
    p = Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(), None)
    assert [(c["name"], c["failed"]) for c in p.report(job.id)["problems"]] == [
        ("Trial balance", True),
        ("Attachments", False),
    ]
    assert p.result(job.id, "test").exists()  # the person may still take it


def test_a_result_from_before_the_choice_is_not_handed_out_as_a_test_copy(tmp_path):
    """It had only the scheduled actions and mail servers off, and could still charge."""
    job = run(tmp_path, FakeRunner())
    store = JobStore(tmp_path / "jobs")
    job.report["result"] = {"size": 1, "sha256": "x"}
    (store.folder(job.id) / "result.zip").write_bytes(b"x")
    store.save(job)
    p = Pipeline(store, FakeRunner(), None)
    view = p.view(job.id)
    assert (view["state"], view["retryable"]) == ("failed", True)
    assert view["error"]["reason"] == "result_from_older_version"
    with pytest.raises(PipelineError):
        p.result(job.id)
    assert p.retry(job.id).state == "ready"
    p.start(job.id)
    assert p.wait(job.id).state == "done"


def test_a_finished_job_leaves_room_for_the_next_one(tmp_path, monkeypatch):
    monkeypatch.setattr(compare, "quality", lambda *_a, **_k: [{"n": 1, "name": "x", "ok": False}])
    job = run(tmp_path, FakeRunner())
    p = Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(), None)
    p.max_open_jobs = 1
    assert job.state == "needs_review"
    p.upload("b.zip", backup_zip())
