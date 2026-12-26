"""Signed links (server/links.py): one upload in, one job's result out, no sign-in."""

import hashlib
import json
import logging
import shlex
from datetime import datetime

import pytest
from engine_fakes import Agent, backup_zip, install
from fake_oidc import FakeIdP
from fastapi.testclient import TestClient
from starlette.requests import ClientDisconnect
from test_identity import BASE, ENV, tool

import odoo_open_migrate.server.identity as identity_mod
import odoo_open_migrate.server.links as links_mod
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.server.api import create_app
from odoo_open_migrate.server.bucket_upload import HideUploadTokens
from odoo_open_migrate.server.identity import OIDC, Principal, Settings


@pytest.fixture
def idp():
    return FakeIdP()


@pytest.fixture
def oidc(idp):
    return OIDC(Settings.from_env(ENV), http=idp.client()).discover()


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    install(monkeypatch)
    return Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(), Agent())


@pytest.fixture
def client(pipeline, oidc):
    with TestClient(create_app(pipeline, oidc), base_url=BASE) as c:
        yield c


@pytest.fixture
def bob(idp):
    return idp.grant("bob-sub", "bob@example.com")


@pytest.fixture
def carol(idp):
    return idp.grant("carol-sub", "carol@example.com")


def answer(result):
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


def upload_link(client, token, **arguments):
    return answer(tool(client, token, "migrate_upload_link", **arguments))


def refused(r):
    assert r.headers["cache-control"] == "no-store"
    return r.status_code, r.json()["reason"]


def done(client, pipeline, token, name="acme.zip"):
    """A job of the token's person, upgraded."""
    auth = {"Authorization": f"Bearer {token}"}
    r = client.post("/api/jobs", files={"file": (name, backup_zip())}, headers=auth)
    jid = r.json()["id"]
    client.post(f"/api/jobs/{jid}/target", json={"target": "19.0"}, headers=auth)
    for app in ("x_theme", "x_custom_quote"):
        client.post(f"/api/jobs/{jid}/apps/{app}", json={"leave_out": True}, headers=auth)
    assert client.post(f"/api/jobs/{jid}/start", headers=auth).status_code == 200
    assert pipeline.wait(jid).state == "done"
    return jid


def tampered(url):
    """The same link with one character of its payload changed."""
    head, _, token = url.rpartition("/")
    return f"{head}/{token[:5]}{'A' if token[5] != 'A' else 'B'}{token[6:]}"


def later(monkeypatch, seconds):
    real = identity_mod.time.time
    monkeypatch.setattr(identity_mod.time, "time", lambda: real() + seconds)


# -- the upload link -----------------------------------------------------------------------


def test_an_upload_link_takes_one_backup_for_that_person(client, pipeline, bob):
    link = upload_link(client, bob, filename="C:/backups/my acme.zip")
    assert set(link) == {"upload_url", "page_url", "curl", "expires_at", "afterwards"}
    assert link["upload_url"].startswith(f"{BASE}/api/links/upload/")
    assert link["page_url"] == f"{BASE}/"
    assert shlex.split(link["curl"]) == [
        "curl", "--globoff", "-T", "my acme.zip", link["upload_url"],
    ]  # fmt: skip
    backup = backup_zip()  # once: a zip holds the time it was made
    r = client.put(link["upload_url"], content=backup)  # no bearer, no cookie
    assert r.status_code == 201, r.text
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert set(body) == {"job", "state", "checking", "error", "next"}
    assert (body["state"], body["error"]) == ("uploaded", None)
    job = pipeline.store.get(body["job"])
    assert (job.owner, job.filename) == ("bob-sub", "my acme.zip")
    assert job.report["check"]["ok"] is True
    assert (pipeline.job_dir(job.id) / "backup.zip").read_bytes() == backup

    assert refused(client.put(link["upload_url"], content=backup_zip())) == (409, "link_used")
    assert len(pipeline.store.all()) == 1


def test_the_curl_line_is_safe_for_any_name(client, bob):
    for name in ("$(id).zip", "a'; id; '.zip", "a\nid.zip", "../../etc/x.zip", "", "x" * 999):
        link = upload_link(client, bob, filename=name)
        words = shlex.split(link["curl"])
        assert len(words) == 5 and words[4] == link["upload_url"]
        assert "/" not in words[3] and "\n" not in words[3] and len(words[3]) <= 200


def test_a_bearer_or_session_does_not_change_whose_upload_it_is(client, pipeline, bob, carol):
    link = upload_link(client, bob)
    r = client.put(
        link["upload_url"], content=backup_zip(), headers={"Authorization": f"Bearer {carol}"}
    )
    assert pipeline.store.get(r.json()["job"]).owner == "bob-sub"


def test_a_tampered_or_expired_upload_link_is_refused(client, pipeline, bob, monkeypatch):
    link = upload_link(client, bob)
    assert refused(client.put(tampered(link["upload_url"]), content=b"x")) == (403, "bad_link")
    for token in ("x", "a.b", "%C3%A9.%C3%A9", "a.b.c", "%2e%2e%2fjobs"):
        r = client.put(f"{BASE}/api/links/upload/{token}", content=b"x")
        assert r.status_code in (403, 405), token
    later(monkeypatch, links_mod.UPLOAD_SECONDS + 1)
    assert refused(client.put(link["upload_url"], content=b"x")) == (403, "bad_link")
    assert list(pipeline.store.root.iterdir()) == []


def test_a_restart_ends_an_upload_link(client, tmp_path, oidc, bob):
    link = upload_link(client, bob)
    again = Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(), Agent())
    with TestClient(create_app(again, oidc), base_url=BASE) as c:
        assert refused(c.put(link["upload_url"], content=backup_zip())) == (403, "bad_link")


def test_the_cap_holds_for_a_length_and_for_a_chunked_body(client, pipeline, bob, monkeypatch):
    monkeypatch.setattr(links_mod, "MAX_BACKUP_BYTES", 1000)
    monkeypatch.setattr("odoo_open_migrate.uploadsteps.MAX_BACKUP_BYTES", 1000)
    link = upload_link(client, bob)
    assert refused(client.put(link["upload_url"], content=b"x" * 1001)) == (413, "too_big")
    sent = []

    def chunks():
        for _ in range(50):
            sent.append(1)
            yield b"x" * 100

    # The refusal on Content-Length left the link usable; bytes that came in use it up.
    assert refused(client.put(link["upload_url"], content=chunks())) == (413, "too_big")
    assert refused(client.put(link["upload_url"], content=chunks())) == (409, "link_used")
    assert list(pipeline.store.root.iterdir()) == []
    assert pipeline._uploading == {}


def test_too_many_jobs_before_and_at_the_put(client, pipeline, bob):
    link = upload_link(client, bob)
    ids = [pipeline.begin_upload(10, "bob-sub")[0] for _ in range(3)]
    result = tool(client, bob, "migrate_upload_link")
    assert result["isError"] and "too_many_jobs" in result["content"][0]["text"]
    assert refused(client.put(link["upload_url"], content=b"x")) == (409, "too_many_jobs")
    pipeline.drop_upload(ids[0])
    assert client.put(link["upload_url"], content=backup_zip()).status_code == 201


def test_a_refused_or_broken_off_upload_leaves_nothing(client, pipeline, bob, monkeypatch):
    link = upload_link(client, bob, filename="notes.zip")
    r = client.put(link["upload_url"], content=b"nope")
    assert refused(r) == (422, "not_a_zip")
    assert "notes.zip" in r.json()["detail"]
    link = upload_link(client, bob)
    assert refused(client.put(link["upload_url"], content=b"")) == (422, "empty_file")

    async def breaks(_request):
        yield b"PK"
        raise ClientDisconnect

    link = upload_link(client, bob)
    monkeypatch.setattr("starlette.requests.Request.stream", breaks)
    assert refused(client.put(link["upload_url"], content=b"x")) == (422, "bad_request")
    assert list(pipeline.store.root.iterdir()) == []
    assert pipeline._uploading == {}


def test_a_backup_that_v1_does_not_upgrade_says_so(client, bob):
    link = upload_link(client, bob)
    data = backup_zip(version="15.0", major_version="15.0", version_info=[15, 0, 0, "final", 0, ""])
    body = client.put(link["upload_url"], content=data).json()
    assert (body["state"], body["error"]["reason"]) == ("failed", "too_old")


def test_the_text_is_honest_about_a_limit_in_front(pipeline, oidc):
    links_mod.gate.base.set(BASE)
    for bucket, words in ((False, "the same limit"), (True, "in parts straight to the storage")):
        text = links_mod.Links(pipeline, oidc, bucket=bucket).upload_link("bob")["afterwards"]
        assert "may refuse a large file" in text and words in text


# -- the handover link ---------------------------------------------------------------------


def test_a_handover_gives_exactly_that_jobs_result(client, pipeline, bob):
    jid = done(client, pipeline, bob)
    other = done(client, pipeline, bob, "second.zip")
    by_tool = answer(tool(client, bob, "migrate_handover", job=jid, mode="test"))
    r = client.post(
        f"/api/jobs/{jid}/handover?mode=test", headers={"Authorization": f"Bearer {bob}"}
    )
    assert (r.status_code, r.headers["cache-control"]) == (200, "no-store")
    assert set(by_tool) == set(r.json())
    data = (pipeline.job_dir(jid) / "result-test.zip").read_bytes()
    assert by_tool | {"url": "", "expires_at": ""} == {
        "url": "",
        "filename": "acme-odoo19-test.zip",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "version": "19.0",
        "edition": "community",
        "apps": [{"module": "web_responsive", "kind": "oca", "version": "19.0", "source": "oca"}],
        "mode": "test",
        "starts": {},
        "problems": [],
        "enterprise": [],
        "python": [],
        "left_behind": None,
        "expires_at": "",
    }
    assert by_tool["url"].startswith(f"{BASE}/api/links/result/")
    for _ in range(2):  # not single use
        r = client.get(by_tool["url"])  # no bearer, no cookie
        assert (r.status_code, r.content) == (200, data)
        assert r.headers["cache-control"] == "no-store"
        assert "acme-odoo19-test.zip" in r.headers["content-disposition"]
    r = client.get(by_tool["url"], headers={"Range": "bytes=10-"})
    assert (r.status_code, r.content) == (206, data[10:])
    # The link says which job; nothing on the request can make it another.
    r = client.get(by_tool["url"], params={"job": other, "job_id": other})
    assert "acme-odoo19-test.zip" in r.headers["content-disposition"]


def test_a_handover_is_for_the_owner_of_a_done_job_only(client, pipeline, bob, carol):
    jid = done(client, pipeline, bob)
    result = tool(client, carol, "migrate_handover", job=jid, mode="test")
    assert result["isError"] and "no_job" in result["content"][0]["text"]
    path = f"/api/jobs/{jid}/handover?mode=test"
    assert refused(client.post(path, headers={"Authorization": f"Bearer {carol}"})) == (
        404,
        "no_job",
    )
    assert refused(client.post(path)) == (401, "unauthorized")
    link = upload_link(client, bob)
    waiting = client.put(link["upload_url"], content=backup_zip()).json()["job"]
    result = tool(client, bob, "migrate_handover", job=waiting, mode="test")
    assert result["isError"] and "wrong_state" in result["content"][0]["text"]


def test_a_tampered_expired_or_deleted_result_link_is_refused(client, pipeline, bob, monkeypatch):
    jid = done(client, pipeline, bob)
    url = answer(tool(client, bob, "migrate_handover", job=jid, mode="test"))["url"]
    assert refused(client.get(tampered(url))) == (403, "bad_link")
    with monkeypatch.context() as m:
        later(m, links_mod.RESULT_SECONDS + 1)
        assert refused(client.get(url)) == (403, "bad_link")
    assert client.get(url).status_code == 200
    pipeline.delete(jid)
    assert refused(client.get(url)) == (404, "no_job")


def test_a_link_is_not_the_other_kind_nor_a_session_and_back(client, pipeline, oidc, bob):
    jid = done(client, pipeline, bob)
    result = answer(tool(client, bob, "migrate_handover", job=jid, mode="test"))["url"]
    upload = upload_link(client, bob)["upload_url"]
    tokens = [u.rpartition("/")[2] for u in (result, upload)]
    session = oidc.session_cookie(Principal("bob-sub"))
    for token in (tokens[1], session):
        assert refused(client.get(f"/api/links/result/{token}")) == (403, "bad_link")
    for token in (tokens[0], session):
        assert refused(client.put(f"/api/links/upload/{token}", content=b"x")) == (403, "bad_link")
    for token in tokens:
        assert client.get("/api/me", headers={"Cookie": f"oom_session={token}"}).status_code == 401
        bearer = {"Authorization": f"Bearer {token}"}
        assert client.get("/api/me", headers=bearer).status_code == 401
        assert oidc.logins.loads(token) is None


def test_a_link_takes_its_own_method_and_opens_nothing_else(client, pipeline, bob):
    jid = done(client, pipeline, bob)
    result = answer(tool(client, bob, "migrate_handover", job=jid, mode="test"))["url"]
    upload = upload_link(client, bob)["upload_url"]
    for method in ("HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
        assert client.request(method, result).status_code == 405, method
    for method in ("HEAD", "GET", "POST", "PATCH", "DELETE", "OPTIONS"):
        assert client.request(method, upload).status_code == 405, method
    for path in ("", "result", f"result/x/../../../jobs/{jid}", "../jobs", "index.html"):
        r = client.get(f"{BASE}/api/links/" + path.replace("..", "%2e%2e"))
        assert r.status_code in (401, 405), path
    assert pipeline.store.get(jid).state == "done"


def test_a_result_link_survives_a_restart(client, pipeline, tmp_path, oidc, bob):
    jid = done(client, pipeline, bob)
    url = answer(tool(client, bob, "migrate_handover", job=jid, mode="test"))["url"]
    again = Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(), Agent())
    with TestClient(create_app(again, oidc), base_url=BASE) as c:
        assert c.get(url).status_code == 200


def test_expires_at_is_no_later_than_the_job_itself(client, pipeline, bob, monkeypatch):
    jid = done(client, pipeline, bob)
    monkeypatch.setattr(links_mod, "delete_at", lambda _job: "2026-01-01T00:00:00+00:00")
    link = answer(tool(client, bob, "migrate_handover", job=jid, mode="test"))
    assert datetime.fromisoformat(link["expires_at"]).year == 2026
    assert link["expires_at"].startswith("2026-01-01")


# -- local mode and the log -----------------------------------------------------------------


def test_local_mode_links_to_the_address_it_is_reached_at(pipeline):
    with TestClient(create_app(pipeline), base_url="http://127.0.0.1:8070") as c:
        link = upload_link(c, "unused")
        assert link["upload_url"].startswith("http://127.0.0.1:8070/api/links/upload/")
        r = c.put(link["upload_url"], content=backup_zip())
        assert pipeline.store.get(r.json()["job"]).owner == "local"


@pytest.mark.parametrize("kind", ["upload", "result"])
def test_the_access_log_hides_the_token(kind):
    args = ("127.0.0.1:5", "GET", f"/api/links/{kind}/abc-_1.def?x=1", "1.1", 200)
    record = logging.LogRecord("a", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', args, None)
    HideUploadTokens().filter(record)
    assert record.getMessage() == f'127.0.0.1:5 - "GET /api/links/{kind}/<token>?x=1 HTTP/1.1" 200'
