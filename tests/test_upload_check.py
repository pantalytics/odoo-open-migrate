"""The check after upload (dump.sql through the filter, no psql)."""

import asyncio
import io
import json
import zipfile

import pytest
from engine_fakes import MANIFEST, Agent, install
from fastapi.testclient import TestClient
from test_dumpguard import GENUINE

from odoo_open_migrate import precheck
from odoo_open_migrate.job import JobStore, PipelineError
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner import RunError
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.server.api import create_app
from odoo_open_migrate.server.mcp import create_mcp

EVIL = {
    "dump_meta_command": b"SET standard_conforming_strings = on;\n\\! id\n",
    "dump_bad_copy": b"COPY public.t (a) TO PROGRAM 'id';\n",
    "extension_not_allowed": b"CREATE EXTENSION IF NOT EXISTS dblink WITH SCHEMA public;\n",
    "dump_custom_format": b"PGDMP\x01\x0e\x00",
}


def zip_with(dump: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(MANIFEST))
        zf.writestr("dump.sql", dump)
        zf.writestr("filestore/ab/ab12", b"x")
    return buf.getvalue()


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    install(monkeypatch)
    return Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(), Agent())


def ready(p: Pipeline, data: bytes | None = None, owner: str = "local") -> str:
    job = p.upload("acme.zip", data or zip_with(GENUINE), owner)
    p.set_target(job.id, "19.0")
    for module in ("x_theme", "x_custom_quote"):
        p.add_code(job.id, module, leave_out=True)
    assert p.store.get(job.id).state == "ready"
    return job.id


# -- the check -------------------------------------------------------------------------


def test_a_genuine_dump_passes_the_check(tmp_path):
    path = tmp_path / "b.zip"
    path.write_bytes(zip_with(GENUINE))
    precheck.scan(path)  # no exception


@pytest.mark.parametrize("reason", sorted(EVIL))
def test_a_malicious_dump_is_refused_with_the_filters_words(tmp_path, reason):
    path = tmp_path / "b.zip"
    path.write_bytes(zip_with(EVIL[reason]))
    with pytest.raises(RunError) as exc:
        precheck.scan(path)
    assert exc.value.reason == reason


def test_the_check_has_a_time_limit(tmp_path):
    path = tmp_path / "b.zip"
    path.write_bytes(zip_with(GENUINE))
    ticks = iter(range(0, 10**9, precheck.MAX_SECONDS + 1))
    with pytest.raises(RunError) as exc:
        precheck.scan(path, clock=lambda: next(ticks))
    assert exc.value.reason == "check_timed_out" and "8 hours" in exc.value.detail


def test_the_checks_bound_is_the_restores():
    from odoo_open_migrate.runner.docker import RESTORE_TIMEOUT

    assert precheck.MAX_SECONDS == RESTORE_TIMEOUT


def test_upload_records_the_check(pipeline):
    job = pipeline.upload("acme.zip", zip_with(GENUINE))
    assert job.state == "uploaded" and job.report["check"]["ok"] is True
    assert job.report["check"]["checked_at"]


def test_a_malicious_dump_is_refused_at_upload_before_any_container(pipeline):
    job = pipeline.upload("acme.zip", zip_with(EVIL["dump_meta_command"]))
    assert (job.state, job.error.reason) == ("failed", "dump_meta_command")
    assert job.report["check"] == {
        "ok": False,
        "reason": "dump_meta_command",
        "checked_at": job.report["check"]["checked_at"],
    }
    assert not (pipeline.job_dir(job.id) / "backup.zip").exists()


def test_a_job_from_before_the_check_is_checked_on_start(pipeline):
    jid = ready(pipeline)
    job = pipeline.store.get(jid)
    del job.report["check"]  # a job made before the check existed
    pipeline.store.save(job)
    with pytest.raises(PipelineError) as exc:
        pipeline.start(jid)
    assert exc.value.reason == "checking"
    assert pipeline.wait_check(jid).report["check"]["ok"] is True
    pipeline.start(jid)
    assert pipeline.wait(jid).state == "done"


def test_start_refuses_a_job_whose_check_failed(pipeline):
    jid = ready(pipeline)
    job = pipeline.store.get(jid)
    job.report["check"] = {"ok": False, "reason": "dump_bad_copy", "checked_at": "x"}
    pipeline.store.save(job)
    with pytest.raises(PipelineError) as exc:
        pipeline.start(jid)
    assert exc.value.reason == "check_not_passed"


# -- starting -------------------------------------------------------------------------


def call(server, name, **args):
    return asyncio.run(server.call_tool(name, args))


def test_a_checked_job_starts_over_the_api_and_mcp(pipeline):
    """No consent step (removed 2026-12-22): the terms accepted at sign-up cover it."""
    jid = ready(pipeline)
    with TestClient(create_app(pipeline)) as c:
        r = c.post(f"/api/jobs/{jid}/start", json={"target": "19.0"})
        assert r.status_code == 200, r.text
        assert "consent" not in r.json() and "consent" not in r.json()["report"]
    assert pipeline.wait(jid).state == "done"
    other = ready(pipeline)
    server, _app = create_mcp(pipeline, protected=True)
    call(server, "migrate_start", job=other)
    assert pipeline.wait(other).state == "done"
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert "consent" not in tools["migrate_start"].description


# -- the check in the background -------------------------------------------------------


@pytest.fixture
def held(monkeypatch):
    """precheck.scan held until `go` is set; `inside` counts the scans running at once."""
    import threading

    state = {"now": 0, "most": 0, "go": threading.Event(), "lock": threading.Lock()}
    real = precheck.scan

    def scan(path, clock=None, stop=lambda: False):
        with state["lock"]:
            state["now"] += 1
            state["most"] = max(state["most"], state["now"])
        try:
            state["go"].wait(10)
            return real(path, stop=stop)
        finally:
            with state["lock"]:
                state["now"] -= 1

    monkeypatch.setattr(precheck, "scan", scan)
    return state


@pytest.mark.async_check
def test_upload_returns_at_once_and_the_check_runs_after(pipeline, held):
    job = pipeline.upload("acme.zip", zip_with(GENUINE))
    assert job.state == "uploaded" and job.report["check"]["busy"] is True
    assert pipeline.view(job.id)["checking"] is True
    assert pipeline._uploading == {}
    pipeline.set_target(job.id, "19.0")
    for module in ("x_theme", "x_custom_quote"):
        pipeline.add_code(job.id, module, leave_out=True)
    with pytest.raises(PipelineError) as exc:
        pipeline.start(job.id)
    assert exc.value.reason == "checking"
    held["go"].set()
    job = pipeline.wait_check(job.id)
    assert job.report["check"]["ok"] is True and pipeline.view(job.id)["checking"] is False
    assert job.state == "ready"


@pytest.mark.async_check
def test_at_most_two_checks_run_at_once(tmp_path, monkeypatch, held):
    install(monkeypatch)
    pipelines = Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(), Agent())
    pipelines.max_open_jobs = 10
    ids = [pipelines.upload("a.zip", zip_with(GENUINE), f"p{i}").id for i in range(4)]
    import time

    time.sleep(0.3)
    assert held["most"] == 2
    held["go"].set()
    assert all(pipelines.wait_check(i).report["check"]["ok"] for i in ids)


@pytest.mark.async_check
def test_mcp_upload_answers_while_the_check_runs(pipeline, held):
    import base64

    server, _app = create_mcp(pipeline, protected=False)
    data = base64.b64encode(zip_with(GENUINE)).decode()
    result = call(server, "migrate_upload", data_base64=data)
    job = json.loads(result.content[0].text)
    assert job["checking"] is True
    held["go"].set()
    assert pipeline.wait_check(job["id"]).report["check"]["ok"] is True


@pytest.mark.async_check
def test_an_unexpected_error_in_the_check_fails_the_job_cleanly(pipeline, monkeypatch, caplog):
    def broken(*_a, **_k):
        raise ValueError("secret detail")

    monkeypatch.setattr(precheck, "scan", broken)
    job = pipeline.wait_check(pipeline.upload("acme.zip", zip_with(GENUINE)).id)
    assert (job.state, job.error.reason) == ("failed", "dump_unreadable")
    assert job.report["check"]["ok"] is False
    assert not (pipeline.job_dir(job.id) / "backup.zip").exists()
    assert pipeline._uploading == {} and pipeline._checks == {}
    assert "ValueError" in caplog.text and "secret detail" not in caplog.text


@pytest.mark.async_check
def test_a_timed_out_check_keeps_the_zip_and_retry_checks_again(pipeline, monkeypatch):
    real = precheck.scan

    def slow(*_a, **_k):
        raise RunError(precheck.TIMED_OUT, "took too long")

    monkeypatch.setattr(precheck, "scan", slow)
    job = pipeline.wait_check(pipeline.upload("acme.zip", zip_with(GENUINE)).id)
    assert (job.state, job.error.reason) == ("failed", "check_timed_out")
    assert (pipeline.job_dir(job.id) / "backup.zip").exists()
    assert pipeline.view(job.id)["retryable"] is True
    monkeypatch.setattr(precheck, "scan", real)
    pipeline.retry(job.id)
    job = pipeline.wait_check(job.id)
    assert (job.state, job.error, job.report["check"]["ok"]) == ("uploaded", None, True)


@pytest.mark.async_check
def test_removing_a_job_while_it_is_checked(pipeline, held):
    job = pipeline.upload("acme.zip", zip_with(GENUINE))
    pipeline.delete(job.id)
    held["go"].set()
    import time

    for _ in range(50):
        if not pipeline._checks:
            break
        time.sleep(0.05)
    assert pipeline._checks == {} and not pipeline.job_dir(job.id).exists()


@pytest.mark.async_check
def test_a_check_cut_off_by_a_restart_begins_again(tmp_path, monkeypatch, held):
    install(monkeypatch)
    store = JobStore(tmp_path / "jobs")
    first = Pipeline(store, FakeRunner(), Agent())
    jid = first.upload("acme.zip", zip_with(GENUINE)).id
    again = Pipeline(store, FakeRunner(), Agent())  # the worker came back
    assert jid in again._checks
    held["go"].set()
    assert again.wait_check(jid).report["check"]["ok"] is True
