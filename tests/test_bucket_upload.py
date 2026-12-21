"""Backups uploaded into an S3 bucket (moto on a free local port), then copied into a job.

moto checks no signatures; the library's own tests check those against AWS's
published examples. What this proves: the routes, the token's owner, the
caps, the copy into the job folder and the delete afterwards.
"""

import hashlib
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from engine_fakes import Agent, backup_zip, install
from fake_oidc import AUDIENCE, CLIENT_ID, CLIENT_SECRET, ISSUER, FakeIdP
from fastapi.testclient import TestClient
from odoo_open_file_upload import Bucket, BucketError, issue, verify

from odoo_open_migrate.__main__ import main
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.serveconf import ConfigError, ServeConfig
from odoo_open_migrate.server import bucket_upload
from odoo_open_migrate.server.api import create_app
from odoo_open_migrate.server.identity import OIDC, Settings

SECRET = b"t" * 32
LOCAL = {"no_proxy": "127.0.0.1,localhost", "NO_PROXY": "127.0.0.1,localhost"}
S3_VARS = ("ENDPOINT", "REGION", "BUCKET", "ACCESS_KEY", "SECRET_KEY", "PATH_STYLE")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def moto_endpoint():
    exe = shutil.which("moto_server", path=str(Path(sys.executable).parent)) or shutil.which(
        "moto_server"
    )
    assert exe, "moto_server is missing: pip install -e '.[dev]'"
    port = _free_port()
    proc = subprocess.Popen(
        [exe, "-H", "127.0.0.1", "-p", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={**os.environ, **LOCAL},
    )
    endpoint = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.time() + 30
    while True:
        try:
            opener.open(endpoint + "/", timeout=1).close()
            break
        except OSError:
            if time.time() > deadline or proc.poll() is not None:
                proc.kill()
                pytest.fail("moto_server did not start")
            time.sleep(0.2)
    yield endpoint
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(autouse=True)
def _no_proxy(monkeypatch):
    for name, value in LOCAL.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def bucket(moto_endpoint, request):
    name = "oom-" + request.node.name.lower().replace("_", "-")[:40].strip("-")
    b = Bucket(moto_endpoint, "eu-central-1", name, "test-access", "test-secret")
    config = (
        "<CreateBucketConfiguration><LocationConstraint>eu-central-1</LocationConstraint>"
        "</CreateBucketConfiguration>"
    )
    b._call("PUT", body=config.encode(), headers={"content-type": "application/xml"})
    return b


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    install(monkeypatch)
    return Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(), Agent())


@pytest.fixture
def client(pipeline, bucket, monkeypatch):
    monkeypatch.setattr(bucket_upload, "token_secret", lambda _oidc: SECRET)
    with TestClient(create_app(pipeline, bucket=bucket)) as c:
        yield c


def put_object(client, token_answer, data: bytes, name="acme.zip") -> str:
    """What upload.js and Uppy do for a small file: sign a PUT, send it to the bucket."""
    signed = client.post(
        token_answer["endpoint"] + "/put",
        json={"name": name, "type": "application/zip", "size": len(data)},
    )
    assert signed.status_code == 200, signed.text
    req = urllib.request.Request(signed.json()["url"], data=data, method="PUT")
    req.add_header("content-length", str(len(data)))
    # urllib would send a form content type, which moto then parses
    req.add_header("content-type", "application/octet-stream")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=10) as resp:
        assert resp.status == 200
    return signed.json()["key"]


def gone(bucket, key) -> bool:
    try:
        bucket.head(key)
    except BucketError as exc:
        return exc.reason == "not_found"
    return False


# -- the whole way ------------------------------------------------------------------------


def test_a_backup_goes_through_the_bucket_into_a_job(client, bucket, pipeline):
    assert client.get("/api/health").json()["bucket"] is True
    answer = client.post("/api/uploads").json()
    assert set(answer) == {"token", "endpoint", "max_bytes"}
    assert answer["endpoint"] == f"/api/uploads/{answer['token']}/s3"
    assert answer["max_bytes"] == 20 * 1024**3

    data = backup_zip()
    key = put_object(client, answer, data)
    assert key.startswith("jobs/") and bucket.head(key) == len(data)

    r = client.post(
        "/api/jobs/from-upload", json={"token": answer["token"], "key": key, "name": "acme.zip"}
    )
    assert r.status_code == 201, r.text
    job = r.json()
    assert (job["state"], job["source"]) == ("uploaded", "16.0")
    copied = pipeline.job_dir(job["id"]) / "backup.zip"
    assert hashlib.sha256(copied.read_bytes()).digest() == hashlib.sha256(data).digest()
    assert gone(bucket, key)
    assert client.get("/api/jobs").json()["jobs"][0]["id"] == job["id"]


def test_the_assets_are_served(client):
    r = client.get("/uploads/assets/upload.js")
    assert r.status_code == 200 and "FileUpload" in r.text


# -- refusals -------------------------------------------------------------------------------


def from_upload(client, token, key, name="acme.zip"):
    return client.post("/api/jobs/from-upload", json={"token": token, "key": key, "name": name})


def test_another_persons_upload_is_not_there(client, bucket):
    token = issue(SECRET, owner="bob", prefix="jobs/b0b/", max_total_bytes=10**6, ttl=60)
    bucket.put("jobs/b0b/x/acme.zip", backup_zip())
    r = from_upload(client, token, "jobs/b0b/x/acme.zip")
    assert (r.status_code, r.json()["reason"]) == (404, "no_upload")
    assert bucket.head("jobs/b0b/x/acme.zip") > 0  # not the caller's to delete


def test_a_key_outside_the_token_is_refused_and_left_alone(client, bucket):
    token = client.post("/api/uploads").json()["token"]
    bucket.put("elsewhere/acme.zip", backup_zip())
    r = from_upload(client, token, "elsewhere/acme.zip")
    assert (r.status_code, r.json()["reason"]) == (403, "upload_refused")
    assert bucket.head("elsewhere/acme.zip") > 0


def test_a_bad_token_is_refused(client):
    r = from_upload(client, "v1.nonsense.sig", "jobs/x/y/acme.zip")
    assert (r.status_code, r.json()["reason"]) == (401, "upload_refused")
    r = client.post("/api/uploads/v1.nonsense.sig/s3/put", json={"name": "a", "size": 1})
    assert r.status_code == 401


def test_a_missing_object_is_no_upload(client):
    token = client.post("/api/uploads").json()["token"]
    r = from_upload(client, token, issue_prefix(token) + "x/acme.zip")
    assert (r.status_code, r.json()["reason"]) == (404, "no_upload")
    assert set(r.json()) == {"reason", "detail"}


def test_over_the_cap_is_too_big_and_deleted(pipeline, bucket, monkeypatch):
    monkeypatch.setattr(bucket_upload, "token_secret", lambda _oidc: SECRET)
    monkeypatch.setattr(bucket_upload, "MAX_BACKUP_BYTES", 100)
    with TestClient(create_app(pipeline, bucket=bucket)) as client:
        token = client.post("/api/uploads").json()["token"]
        prefix = issue_prefix(token)
        key = prefix + "x/acme.zip"
        bucket.put(key, backup_zip())
        r = from_upload(client, token, key)
    assert (r.status_code, r.json()["reason"]) == (413, "too_big")
    assert "20 GiB" in r.json()["detail"]
    assert gone(bucket, key)
    assert pipeline.store.all("local") == []


def test_a_refused_zip_leaves_nothing_behind(client, bucket, pipeline):
    token = client.post("/api/uploads").json()["token"]
    key = issue_prefix(token) + "x/notes.zip"
    bucket.put(key, b"not a zip at all")
    r = from_upload(client, token, key, "notes.zip")
    assert r.status_code == 422, r.text
    assert gone(bucket, key)
    assert pipeline.store.all("local") == []


def test_the_body_wants_all_three_fields(client):
    r = client.post("/api/jobs/from-upload", json={"token": "x", "key": "y"})
    assert (r.status_code, r.json()["reason"]) == (422, "bad_request")


def issue_prefix(token: str) -> str:
    return verify(SECRET, token).prefix


# -- copying ----------------------------------------------------------------------------------


class Breaking:
    """A bucket whose stream breaks once after the first chunk."""

    def __init__(self, data: bytes, breaks: int = 1):
        self.data, self.breaks, self.starts = data, breaks, []

    def open_stream(self, key, chunk_size=4, start=0):
        self.starts.append(start)

        def chunks():
            pos = start
            while pos < len(self.data):
                if pos > start and self.breaks:
                    self.breaks -= 1
                    raise BucketError("unreachable", "reset")
                yield self.data[pos : pos + chunk_size]
                pos += chunk_size

        return chunks()


def test_a_broken_connection_goes_on_from_the_offset(tmp_path):
    data = b"0123456789abcdef"
    fake = Breaking(data, breaks=2)
    bucket_upload.copy_object(fake, "k", tmp_path / "out", len(data))
    assert (tmp_path / "out").read_bytes() == data
    assert fake.starts == [0, 4, 8]


def test_more_breaks_than_three_give_up(tmp_path):
    fake = Breaking(b"x" * 40, breaks=10)
    with pytest.raises(BucketError):
        bucket_upload.copy_object(fake, "k", tmp_path / "out", 40)
    assert len(fake.starts) == 4


def test_a_short_object_is_refused(tmp_path):
    fake = Breaking(b"x" * 8, breaks=0)
    with pytest.raises(Exception) as exc:
        bucket_upload.copy_object(fake, "k", tmp_path / "out", 9)
    assert exc.value.reason == "bucket_unreachable"


# -- without a bucket, as before ----------------------------------------------------------------


def test_without_a_bucket_the_multipart_upload_is_the_way_in(pipeline):
    with TestClient(create_app(pipeline)) as client:
        assert client.get("/api/health").json()["bucket"] is False
        for path in ("/api/uploads", "/api/jobs/from-upload"):
            r = client.post(path, json={})
            assert (r.status_code, r.json()["reason"]) == (404, "no_bucket")
        files = {"file": ("acme.zip", backup_zip(), "application/zip")}
        assert client.post("/api/jobs", files=files).status_code == 201
        assert client.get("/uploads/assets/upload.js").status_code == 404


# -- settings and start-up ----------------------------------------------------------------------


@pytest.fixture
def clean_env(monkeypatch):
    for name in ("OOM_OIDC_ISSUER", "ANTHROPIC_API_KEY", *(f"OOM_UPLOAD_S3_{v}" for v in S3_VARS)):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def full_env(endpoint="https://nbg1.your-objectstorage.com") -> dict:
    return {
        "OOM_UPLOAD_S3_ENDPOINT": endpoint,
        "OOM_UPLOAD_S3_REGION": "nbg1",
        "OOM_UPLOAD_S3_BUCKET": "uploads-test",
        "OOM_UPLOAD_S3_ACCESS_KEY": "access-for-tests",
        "OOM_UPLOAD_S3_SECRET_KEY": "secret-for-tests",
    }


def test_the_bucket_is_read_from_the_settings():
    assert ServeConfig.from_env({}).upload_bucket is None
    b = ServeConfig.from_env(full_env()).upload_bucket
    assert (b.bucket, b.region, b.endpoint) == (
        "uploads-test",
        "nbg1",
        "https://nbg1.your-objectstorage.com",
    )


@pytest.mark.parametrize("drop", ["OOM_UPLOAD_S3_SECRET_KEY", "OOM_UPLOAD_S3_ENDPOINT"])
def test_some_settings_but_not_all_is_misconfigured(drop):
    env = full_env()
    del env[drop]
    with pytest.raises(ConfigError) as exc:
        ServeConfig.from_env(env)
    assert exc.value.reason == "misconfigured"
    assert drop in exc.value.detail


def run_serve(monkeypatch, argv):
    import uvicorn

    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(app=app, **kw))
    code = main(["serve", *argv])
    return code, seen


def test_serve_stops_on_a_half_configured_bucket(clean_env, tmp_path, capsys):
    clean_env.setenv("OOM_UPLOAD_S3_BUCKET", "uploads-test")
    code, seen = run_serve(clean_env, ["--fake", "--jobs", str(tmp_path)])
    assert (code, seen) == (2, {})
    err = capsys.readouterr().err
    assert "Refused (misconfigured)" in err and "OOM_UPLOAD_S3_ENDPOINT" in err


def test_serve_says_where_uploads_go_and_never_a_key(clean_env, tmp_path, capsys):
    code, seen = run_serve(clean_env, ["--fake", "--jobs", str(tmp_path)])
    assert code == 0
    assert bucket_upload.NOT_SET in capsys.readouterr().out

    for name, value in full_env().items():
        clean_env.setenv(name, value)
    code, seen = run_serve(clean_env, ["--fake", "--jobs", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0 and "uploads go through the bucket uploads-test" in out
    assert "secret-for-tests" not in out and "access-for-tests" not in out
    health = TestClient(seen["app"]).get("/api/health").json()
    assert health["bucket"] is True


# -- signed in: the token secret and the gate ------------------------------------------------------

BASE = "https://migrate.example.com"
OIDC_ENV = {
    "OOM_OIDC_ISSUER": ISSUER,
    "OOM_OIDC_CLIENT_ID": CLIENT_ID,
    "OOM_OIDC_CLIENT_SECRET": CLIENT_SECRET,
    "OOM_SESSION_SECRET": "x" * 40,
    "OOM_BASE_URL": BASE,
    "OOM_OIDC_AUDIENCE": AUDIENCE,
}


def test_the_token_secret_comes_from_the_session_secret():
    idp = FakeIdP()
    oidc = OIDC(Settings.from_env(OIDC_ENV), http=idp.client()).discover()
    assert bucket_upload.token_secret(oidc) == bucket_upload.token_secret(oidc)
    assert len(bucket_upload.token_secret(oidc)) == 32
    assert bucket_upload.token_secret(None) != bucket_upload.token_secret(None)


def test_signed_in_the_signer_routes_pass_the_gate_from_this_site_only(pipeline, bucket):
    idp = FakeIdP()
    oidc = OIDC(Settings.from_env(OIDC_ENV), http=idp.client()).discover()
    with TestClient(create_app(pipeline, oidc, bucket=bucket), base_url=BASE) as client:
        assert client.post("/api/uploads").status_code == 401
        r = client.get("/auth/login", follow_redirects=False)
        at_idp = idp.client().get(r.headers["location"], follow_redirects=False)
        client.get(at_idp.headers["location"], follow_redirects=False)

        answer = client.post("/api/uploads", headers={"origin": BASE}).json()
        body = {"name": "acme.zip", "type": "application/zip", "size": 10}
        put = answer["endpoint"] + "/put"
        assert client.post(put, json=body, headers={"origin": BASE}).status_code == 200
        r = client.post(put, json=body, headers={"origin": "https://evil.example.com"})
        assert (r.status_code, r.json()["reason"]) == (403, "bad_origin")
        assert client.get("/uploads/assets/upload.css").status_code == 200

        data = backup_zip()
        key = put_object(client, answer, data)
        r = from_upload(client, answer["token"], key)
        assert r.status_code == 201, r.text
        assert r.json()["id"] in [j.id for j in pipeline.store.all("alice-sub")]


def test_a_backup_of_several_chunks_arrives_whole(client, bucket, pipeline):
    import io
    import json
    import zipfile

    from engine_fakes import MANIFEST

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.json", json.dumps(MANIFEST))
        zf.writestr("dump.sql", "-- demo\n")
        zf.writestr("filestore/ab/big", os.urandom(17 << 20))  # three 8 MiB chunks to copy
    data = buf.getvalue()
    token = client.post("/api/uploads").json()["token"]
    key = issue_prefix(token) + "x/big.zip"
    bucket.put(key, data)
    r = from_upload(client, token, key, "big.zip")
    assert r.status_code == 201, r.text
    copied = pipeline.job_dir(r.json()["id"]) / "backup.zip"
    assert hashlib.sha256(copied.read_bytes()).hexdigest() == hashlib.sha256(data).hexdigest()
    assert gone(bucket, key)
