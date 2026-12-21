import asyncio
import base64
import io
import json
import time
import zipfile

import pytest
from engine_fakes import Agent, backup_zip, install, module_zip
from fastapi.testclient import TestClient

from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.server.api import create_app
from odoo_open_migrate.server.mcp import create_mcp

TOKEN = "s3cret-for-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    install(monkeypatch)
    return Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(fail_hop="17.0 to 18.0"), Agent())


@pytest.fixture
def client(pipeline):
    with TestClient(create_app(pipeline, token=TOKEN), headers=AUTH) as c:
        yield c


def until(client, job_id, *states, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["state"] in states and not job["report"].get("agent", {}).get("busy"):
            return job
        time.sleep(0.02)
    raise AssertionError(f"job stayed {job['state']}")


def test_the_whole_flow_over_http(client):
    r = client.post("/api/jobs", files={"file": ("acme.zip", backup_zip(), "application/zip")})
    assert r.status_code == 201, r.text
    job = r.json()
    assert (job["state"], job["source"], job["modules"]) == ("uploaded", "16.0", 7)
    jid = job["id"]

    r = client.post(f"/api/jobs/{jid}/target", json={"target": "19.0"})
    assert r.json()["state"] == "needs_code"

    r = client.post(
        f"/api/jobs/{jid}/apps/x_theme",
        files={"file": ("x_theme.zip", module_zip("x_theme"), "application/zip")},
    )
    assert r.status_code == 200, r.text
    r = client.post(f"/api/jobs/{jid}/apps/x_custom_quote", json={"leave_out": True})
    assert r.json()["state"] == "ready"

    assert client.post(f"/api/jobs/{jid}/start").status_code == 200
    job = until(client, jid, "needs_fix")
    assert job["hop"] == "17.0 to 18.0"
    assert job["step"] == [2, 3]
    fix = job["proposal"]
    assert fix["kind"] == "sql"

    r = client.post(f"/api/jobs/{jid}/chat", json={"text": "Is this safe?"})
    assert r.json()["answer"].endswith("Is this safe?")

    r = client.post(f"/api/jobs/{jid}/fixes/{fix['id']}/approve")
    assert r.status_code == 200
    job = until(client, jid, "done")
    assert job["report"]["checks"][0]["n"] == 7

    report = client.get(f"/api/jobs/{jid}/report").json()
    assert [h["ok"] for h in report["report"]["hops"]] == [True, False, True, True]

    r = client.get(f"/api/jobs/{jid}/result")
    assert r.status_code == 200
    assert 'filename="acme-odoo19.zip"' in r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert json.loads(zf.read("manifest.json"))["version"] == "19.0"


def test_errors_are_named(client):
    r = client.post("/api/jobs", files={"file": ("x.zip", b"nope", "application/zip")})
    assert (r.status_code, r.json()["reason"]) == (422, "not_a_zip")
    assert client.get("/api/jobs/abc123").json() == {
        "reason": "no_job",
        "detail": "there is no job abc123",
    }
    jid = client.post("/api/jobs", files={"file": ("a.zip", backup_zip())}).json()["id"]
    r = client.post(f"/api/jobs/{jid}/start")
    assert (r.status_code, r.json()["reason"]) == (409, "wrong_state")
    r = client.post(f"/api/jobs/{jid}/target", json={"target": "21.0"})
    assert r.json()["reason"] == "target_unsupported"
    r = client.get(f"/api/jobs/{jid}/result")
    assert r.json()["reason"] == "wrong_state"


def test_token_is_required_on_api_and_mcp_but_not_health(pipeline):
    with TestClient(create_app(pipeline, token=TOKEN)) as c:
        assert c.get("/api/health").json()["ok"] is True
        assert c.get("/api/jobs/abc").status_code == 401
        assert c.post("/mcp", json={}).status_code == 401
        wrong = {"Authorization": "Bearer nope"}
        assert c.get("/api/jobs/abc", headers=wrong).json()["reason"] == "unauthorized"
        assert c.get("/").status_code == 200  # the screens load; they send the token


def test_without_a_token_it_is_open_for_local_use(pipeline):
    with TestClient(create_app(pipeline, token="")) as c:
        assert c.get("/api/jobs/abc").json()["reason"] == "no_job"
        page = c.get("/")
        assert "Upgrade your Odoo" in page.text


def test_mcp_lists_the_tools(pipeline):
    server, _app = create_mcp(pipeline, protected=True)
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {
        "migrate_upload",
        "migrate_status",
        "migrate_set_target",
        "migrate_add_code",
        "migrate_start",
        "migrate_read_log",
        "migrate_query",
        "migrate_propose_fix",
        "migrate_approve_fix",
        "migrate_report",
    }


def test_mcp_upload_and_status_over_http(client, pipeline):
    rpc = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "migrate_upload",
            "arguments": {
                "data_base64": base64.b64encode(backup_zip()).decode(),
                "filename": "acme.zip",
            },
        },
    }
    headers = {
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-06-18",
    }
    r = client.post("/mcp", json=rpc, headers=headers)
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert not result.get("isError"), result
    job = json.loads(result["content"][0]["text"])
    assert job["state"] == "uploaded"
    assert pipeline.store.get(job["id"]).filename == "acme.zip"

    rpc["params"] = {"name": "migrate_status", "arguments": {"job": "nope99"}}
    result = client.post("/mcp", json=rpc, headers=headers).json()["result"]
    assert result["isError"]
    assert "no_job" in result["content"][0]["text"]


def test_serve_refuses_to_listen_wide_without_a_token(monkeypatch, capsys):
    from odoo_open_migrate.__main__ import main

    monkeypatch.delenv("MIGRATE_TOKEN", raising=False)
    assert main(["serve", "--fake", "--host", "0.0.0.0"]) == 2
    assert "no_token" in capsys.readouterr().err
