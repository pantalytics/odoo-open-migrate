"""The check after upload (dump.sql through the filter, no psql) and the person's consent."""

import asyncio
import io
import json
import zipfile

import pytest
from engine_fakes import MANIFEST, Agent, install
from fake_oidc import FakeIdP
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError
from test_dumpguard import GENUINE
from test_identity import BASE, ENV, MCP_HEADERS, rpc, sign_in

from odoo_open_migrate import consent, precheck
from odoo_open_migrate.job import JobStore, PipelineError
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner import RunError
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.server.api import create_app
from odoo_open_migrate.server.identity import OIDC, Settings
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
    assert exc.value.reason == "dump_unreadable" and "minutes" in exc.value.detail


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


def test_start_refuses_a_job_whose_check_did_not_pass(pipeline):
    jid = ready(pipeline)
    job = pipeline.store.get(jid)
    del job.report["check"]  # a job from before the check, say
    pipeline.store.save(job)
    with pytest.raises(PipelineError) as exc:
        pipeline.start(jid, consent=True, door="screen")
    assert exc.value.reason == "check_not_passed"


# -- consent in the pipeline -----------------------------------------------------------


def test_start_without_consent_is_refused_and_the_api_cannot_give_it(pipeline):
    jid = ready(pipeline)
    with pytest.raises(PipelineError) as exc:
        pipeline.start(jid)
    assert (exc.value.reason, exc.value.status) == ("consent_needed", 409)
    for door in ("api", "mcp"):
        with pytest.raises(PipelineError) as exc:
            pipeline.start(jid, consent=True, door=door, sub="someone")
        assert (exc.value.reason, exc.value.status) == ("consent_needed", 403)
    assert "consent" not in pipeline.store.get(jid).report
    assert pipeline.view(jid)["consent"] == {"given": False, "text": consent.TEXT}


def test_the_screens_consent_is_recorded_once_per_job(pipeline):
    jid = ready(pipeline)
    pipeline.start(jid, consent=True, door="screen", sub="alice")
    job = pipeline.wait(jid)
    given = job.report["consent"]
    assert (given["sub"], given["door"], given["text"]) == ("alice", "screen", consent.TEXT)
    assert given["at"] and pipeline.view(jid)["consent"]["given"] is True


class RestoreBreaks(FakeRunner):
    def restore(self, job_dir, backup_zip):
        raise RunError("image_pull_failed", "the pull broke")


def test_a_job_with_consent_starts_again_without_asking(tmp_path, monkeypatch):
    install(monkeypatch)
    p = Pipeline(JobStore(tmp_path / "jobs"), RestoreBreaks())
    jid = ready(p)
    p.start(jid, consent=True, door="screen", sub="alice")
    assert p.wait(jid).state == "failed"
    p.retry(jid)
    p.start(jid)  # the API, an AI: the yes is on the job already
    assert p.store.get(jid).report["consent"]["sub"] == "alice"


# -- the doors -------------------------------------------------------------------------


def call(server, name, **args):
    return asyncio.run(server.call_tool(name, args))


def test_local_screen_start_needs_the_box(pipeline):
    jid = ready(pipeline)
    with TestClient(create_app(pipeline)) as c:
        r = c.post(f"/api/jobs/{jid}/start", json={"target": "19.0"})
        assert (r.status_code, r.json()["reason"]) == (409, "consent_needed")
        assert "Tick the box" in r.json()["detail"]
        r = c.post(f"/api/jobs/{jid}/start", json={"target": "19.0", "consent": "yes"})
        assert r.json()["reason"] == "consent_needed"  # only true counts
        r = c.post(f"/api/jobs/{jid}/start", json={"target": "19.0", "consent": True})
        assert r.status_code == 200, r.text
        assert r.json()["report"]["consent"]["door"] == "screen"


def test_mcp_start_without_consent_gives_the_persons_link(pipeline):
    jid = ready(pipeline)
    server, _app = create_mcp(pipeline, protected=True, base_url=BASE)
    with pytest.raises(ToolError) as exc:
        call(server, "migrate_start", job=jid)
    text = str(exc.value)
    assert "consent_needed: " in text and f"{BASE}/#job={jid}" in text
    assert "You cannot do this for them" in text
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert "consent" not in json.dumps(tools["migrate_start"].input_schema["properties"])
    assert "consent_needed" in tools["migrate_start"].description


@pytest.fixture
def idp():
    return FakeIdP()


@pytest.fixture
def oidc_client(pipeline, idp):
    oidc = OIDC(Settings.from_env(ENV), http=idp.client()).discover()
    with TestClient(create_app(pipeline, oidc), base_url=BASE) as c:
        yield c


def test_a_bearer_cannot_consent_a_signed_in_screen_can(oidc_client, pipeline, idp):
    sign_in(oidc_client, idp)  # the fake provider signs in as its default person
    sub = oidc_client.get("/api/me").json()["sub"]
    jid = ready(pipeline, owner=sub)
    token = idp.grant(sub, "person@example.com")
    bearer = {"Authorization": f"Bearer {token}"}
    r = oidc_client.post(f"/api/jobs/{jid}/start", json={"consent": True}, headers=bearer)
    assert (r.status_code, r.json()["reason"]) == (403, "consent_needed")
    headers = MCP_HEADERS | bearer
    r = oidc_client.post("/mcp", json=rpc("migrate_start", job=jid), headers=headers)
    result = r.json()["result"]
    assert result["isError"] and f"{BASE}/#job={jid}" in result["content"][0]["text"]
    assert "consent" not in pipeline.store.get(jid).report

    r = oidc_client.post(f"/api/jobs/{jid}/start", json={"consent": True})  # the session
    assert r.status_code == 200, r.text
    given = pipeline.store.get(jid).report["consent"]
    assert (given["sub"], given["door"]) == (sub, "screen")
