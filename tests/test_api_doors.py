"""The HTTP and MCP doors: no blocking, streamed uploads, the new routes and fields."""

import asyncio
import base64
import json
import threading
import time

import pytest
from engine_fakes import Agent, backup_zip, install, module_zip
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError

import odoo_open_migrate.server.api as api_mod
import odoo_open_migrate.server.mcp as mcp_mod
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.serveconf import SOURCE_URL
from odoo_open_migrate.server.api import create_app
from odoo_open_migrate.server.mcp import create_mcp


class SlowAgent(Agent):
    """Answers the chat only once let go."""

    def __init__(self):
        super().__init__()
        self.inside = threading.Event()
        self.go = threading.Event()

    def answer(self, job, text, tools):
        self.inside.set()
        self.go.wait(10)
        return super().answer(job, text, tools)


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    install(monkeypatch)
    return Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(fail_hop="16.0 to 17.0"), Agent())


@pytest.fixture
def client(pipeline):
    with TestClient(create_app(pipeline)) as c:
        yield c


def upload(client, data=None, name="acme.zip"):
    return client.post("/api/jobs", files={"file": (name, backup_zip() if data is None else data)})


def paused(client, pipeline):
    jid = upload(client).json()["id"]
    client.post(f"/api/jobs/{jid}/target", json={"target": "19.0"})
    client.post(f"/api/jobs/{jid}/apps/x_theme", json={"leave_out": True})
    client.post(f"/api/jobs/{jid}/apps/x_custom_quote", json={"leave_out": True})
    assert client.post(f"/api/jobs/{jid}/start", json={"target": "19.0"}).status_code == 200
    pipeline.wait(jid)
    return jid


def test_a_slow_ai_answer_does_not_hold_up_other_requests(tmp_path, monkeypatch):
    install(monkeypatch)
    agent = SlowAgent()
    pipeline = Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(fail_hop="16.0 to 17.0"), agent)
    with TestClient(create_app(pipeline)) as c:
        jid = paused(c, pipeline)
        answers = []
        chat = threading.Thread(
            target=lambda: answers.append(c.post(f"/api/jobs/{jid}/chat", json={"text": "Why?"}))
        )
        chat.start()
        assert agent.inside.wait(5)
        started = time.monotonic()
        assert c.get("/api/health").status_code == 200
        assert c.get(f"/api/jobs/{jid}").status_code == 200
        assert time.monotonic() - started < 2
        agent.go.set()
        chat.join(10)
        assert answers[0].status_code == 200


def test_health_says_whether_docker_and_the_ai_are_there(client):
    assert client.get("/api/health").json() | {"version": ""} == {
        "ok": True,
        "version": "",
        "docker": False,
        "ai": True,
        "support_url": None,
        "source_url": SOURCE_URL,
        "bucket": False,
    }


def test_the_backup_is_written_to_the_job_while_it_arrives(client, pipeline, monkeypatch):
    async def no_spool(*_args, **_kwargs):
        raise AssertionError("the form parser spools the file to /tmp")

    monkeypatch.setattr("starlette.requests.Request.form", no_spool)
    sent = backup_zip()  # once: a zip holds the time it was made
    r = upload(client, sent)
    assert r.status_code == 201, r.text
    assert (pipeline.job_dir(r.json()["id"]) / "backup.zip").read_bytes() == sent


def test_a_backup_over_the_cap_is_refused_early_and_while_it_streams(client, tmp_path, monkeypatch):
    monkeypatch.setattr(api_mod, "MAX_BACKUP_BYTES", 1000)
    r = client.post(
        "/api/jobs",
        content=b"x" * 10,
        headers={"content-type": "multipart/form-data; boundary=b", "content-length": "99999999"},
    )
    assert (r.status_code, r.json()["reason"]) == (413, "too_big")
    r = upload(client, b"x" * 5000)
    assert (r.status_code, r.json()["reason"]) == (413, "too_big")
    assert not list((tmp_path / "jobs").iterdir())


def test_an_upload_without_the_file_field_or_empty_is_named(client, tmp_path):
    r = client.post("/api/jobs", files={"other": ("a.zip", b"x")})
    assert (r.status_code, r.json()["reason"]) == (422, "no_file")
    r = upload(client, b"", name="notes.zip")
    assert r.json() == {"reason": "empty_file", "detail": "The file notes.zip is empty"}
    assert not list((tmp_path / "jobs").iterdir())


def test_a_refused_upload_names_the_file_as_sent_never_the_workers_copy(client):
    r = upload(client, b"nope", name="october.zip")
    assert r.json() == {"reason": "not_a_zip", "detail": "The file october.zip is not a zip"}
    assert "backup.zip" not in json.dumps(upload(client, b"nope", name="").json())


def test_an_app_zip_over_200_mb_is_refused_before_it_is_read(client, pipeline, monkeypatch):
    monkeypatch.setattr(api_mod, "CODE_MAX_BYTES", 100)
    jid = upload(client).json()["id"]
    client.post(f"/api/jobs/{jid}/target", json={"target": "19.0"})
    r = client.post(
        f"/api/jobs/{jid}/apps/x_theme", files={"file": ("t.zip", b"x" * 500, "application/zip")}
    )
    assert (r.status_code, r.json()["reason"]) == (413, "too_big")
    r = client.post(
        f"/api/jobs/{jid}/apps/x_theme",
        files={"file": ("t.zip", module_zip("x_theme"), "application/zip")},
    )
    assert (r.status_code, r.json()["reason"]) == (413, "too_big")
    monkeypatch.setattr(api_mod, "CODE_MAX_BYTES", 10**6)
    r = client.post(
        f"/api/jobs/{jid}/apps/x_theme",
        files={"file": ("t.zip", module_zip("x_theme"), "application/zip")},
    )
    assert r.status_code == 200, r.text
    assert not list(pipeline.job_dir(jid).glob(".upload-*"))


def test_start_says_which_target_it_expects(client):
    jid = upload(client).json()["id"]
    client.post(f"/api/jobs/{jid}/target", json={"target": "19.0"})
    client.post(f"/api/jobs/{jid}/apps/x_theme", json={"leave_out": True})
    client.post(f"/api/jobs/{jid}/apps/x_custom_quote", json={"leave_out": True})
    r = client.post(f"/api/jobs/{jid}/start", json={"target": "18.0"})
    assert (r.status_code, r.json()["reason"]) == (409, "target_changed")


def test_retry_route(client, pipeline):
    jid = upload(client).json()["id"]
    r = client.post(f"/api/jobs/{jid}/retry")
    assert (r.status_code, r.json()["reason"]) == (409, "wrong_state")


def test_the_log_route_is_plain_text_redacted_and_capped(client, pipeline, monkeypatch):
    jid = paused(client, pipeline)
    r = client.get(f"/api/jobs/{jid}/log")
    assert r.headers["content-type"].startswith("text/plain")
    assert "x_old_ref" in r.text
    log = pipeline.job_dir(jid) / "logs" / "16.0-17.0.log"
    log.write_text("".join(f"ERROR x: bad value 'Acme Ltd {i}'\n" for i in range(3000)))
    text = client.get(f"/api/jobs/{jid}/log", params={"lines": 99999}).text
    assert len(text.splitlines()) == 2000
    assert "Acme" not in text
    r = client.get(f"/api/jobs/{jid}/log", params={"hop": "18.0 to 19.0"})
    assert (r.status_code, r.json()["reason"]) == (404, "no_log")


def test_the_screens_approve_through_the_screen_door(client, pipeline):
    jid = paused(client, pipeline)
    fix = client.get(f"/api/jobs/{jid}").json()["proposal"]
    client.post(f"/api/jobs/{jid}/fixes/{fix['id']}/approve")
    approvals = pipeline.wait(jid).report["approvals"]
    assert [(a["door"], a["sub"]) for a in approvals] == [("screen", "local")]


# MCP ---------------------------------------------------------------------------


def call(server, name, **args):
    return asyncio.run(server.call_tool(name, args))


def text_of(result):
    assert not result.is_error, result
    return json.loads(result.content[0].text)


def test_mcp_report_is_the_same_as_the_route(client, pipeline):
    jid = paused(client, pipeline)
    server, _app = create_mcp(pipeline, protected=False)
    assert (
        text_of(call(server, "migrate_report", job=jid))
        == client.get(f"/api/jobs/{jid}/report").json()
    )


def test_mcp_approve_is_recorded_as_mcp(client, pipeline):
    jid = paused(client, pipeline)
    server, _app = create_mcp(pipeline, protected=False)
    fix = client.get(f"/api/jobs/{jid}").json()["proposal"]
    text_of(call(server, "migrate_approve_fix", job=jid, fix_id=fix["id"]))
    assert pipeline.wait(jid).report["approvals"][0]["door"] == "mcp"


def test_mcp_base64_over_64_mib_is_refused_before_decoding(pipeline, monkeypatch):
    monkeypatch.setattr(mcp_mod, "MAX_BASE64", 100)
    server, _app = create_mcp(pipeline, protected=False)
    data = base64.b64encode(backup_zip()).decode()
    with pytest.raises(ToolError, match="too_big: data_base64 is larger than 64 MiB; give a url"):
        call(server, "migrate_upload", data_base64=data)


def test_mcp_start_target_and_retry(client, pipeline):
    server, _app = create_mcp(pipeline, protected=False)
    jid = upload(client).json()["id"]
    client.post(f"/api/jobs/{jid}/target", json={"target": "19.0"})
    client.post(f"/api/jobs/{jid}/apps/x_theme", json={"leave_out": True})
    client.post(f"/api/jobs/{jid}/apps/x_custom_quote", json={"leave_out": True})
    with pytest.raises(ToolError, match="target_changed:"):
        call(server, "migrate_start", job=jid, target="17.0")
    with pytest.raises(ToolError, match="wrong_state:"):
        call(server, "migrate_retry", job=jid)


# serve ------------------------------------------------------------------------------


def test_serve_refuses_without_docker(monkeypatch, capsys):
    from odoo_open_migrate.__main__ import main
    from odoo_open_migrate.runner import RunError
    from odoo_open_migrate.runner.docker import DockerRunner

    def missing(self):
        raise RunError("docker_missing", "the Docker daemon does not answer")

    monkeypatch.delenv("OOM_OIDC_ISSUER", raising=False)
    monkeypatch.setattr(DockerRunner, "check_docker", missing)
    assert main(["serve"]) == 2
    assert "docker_missing" in capsys.readouterr().err


def test_serve_says_when_the_ai_is_off(monkeypatch, capsys, tmp_path):
    import uvicorn

    from odoo_open_migrate.__main__ import main

    monkeypatch.delenv("OOM_OIDC_ISSUER", raising=False)
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: None)
    assert main(["serve", "--fake", "--no-ai", "--jobs", str(tmp_path / "j")]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 2 and "The AI is off: --no-ai was given" in out
    assert "OOM_UPLOAD_S3_* not set: uploads come in as multipart, as before" in out


def _raw_upload(client, body):
    return client.post(
        "/api/jobs", content=body, headers={"content-type": "multipart/form-data; boundary=b"}
    )


def test_a_body_without_the_boundary_is_bad_request(client, tmp_path):
    r = _raw_upload(client, b"no boundary in here at all")
    assert (r.status_code, r.json()["reason"]) == (422, "bad_request")
    assert not list((tmp_path / "jobs").iterdir())


def test_a_body_cut_before_the_closing_delimiter_leaves_no_job(client, tmp_path):
    head = (
        b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.zip"\r\n'
        b"Content-Type: application/zip\r\n\r\n"
    )
    for body in (head + backup_zip()[:100], head + backup_zip() + b"\r\n--b", head):
        r = _raw_upload(client, body)
        assert (r.status_code, r.json()["reason"]) == (422, "bad_request"), body[-20:]
        assert "broke off" in r.json()["detail"]
    assert not list((tmp_path / "jobs").iterdir())


def test_an_endless_part_header_is_bad_request(client, tmp_path):
    r = _raw_upload(client, b"--b\r\nX-Long: " + b"a" * 20_000 + b"\r\n\r\nx\r\n--b--\r\n")
    assert (r.status_code, r.json()["reason"]) == (422, "bad_request")
    assert not list((tmp_path / "jobs").iterdir())


def test_a_second_chat_while_one_runs_is_ai_busy_and_the_reservation_settles(tmp_path, monkeypatch):
    install(monkeypatch)
    agent = SlowAgent()
    pipeline = Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(fail_hop="16.0 to 17.0"), agent)
    with TestClient(create_app(pipeline)) as c:
        jid = paused(c, pipeline)
        before = pipeline.store.get(jid).ai_cost_eur
        answers = []
        chat = threading.Thread(
            target=lambda: answers.append(c.post(f"/api/jobs/{jid}/chat", json={"text": "Why?"}))
        )
        chat.start()
        assert agent.inside.wait(5)
        held = pipeline.store.get(jid).report["agent"]
        assert held["chatting"] is True and held["reserved_eur"] == agent.cap_eur - before
        r = c.post(f"/api/jobs/{jid}/chat", json={"text": "And?"})
        assert (r.status_code, r.json()["reason"]) == (409, "ai_busy")
        fix = c.get(f"/api/jobs/{jid}").json()["proposal"]
        r = c.post(f"/api/jobs/{jid}/fixes/{fix['id']}/approve")
        assert (r.status_code, r.json()["reason"]) == (409, "ai_busy")
        agent.go.set()
        chat.join(10)
        assert answers[0].status_code == 200
        job = pipeline.store.get(jid)
        assert "chatting" not in job.report["agent"] and "reserved_eur" not in job.report["agent"]
        assert job.ai_cost_eur == before + Agent.COST


def test_chat_only_when_the_job_stopped(client, pipeline):
    jid = upload(client).json()["id"]
    r = client.post(f"/api/jobs/{jid}/chat", json={"text": "Why?"})
    assert (r.status_code, r.json()["reason"]) == (409, "wrong_state")
