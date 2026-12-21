# ruff: noqa: F811  (the fixtures come from test_bucket_upload)
"""The bucket upload's checks before any byte is sent, one owner's budget, the copy's
resume after a stream that ends early, and the token kept out of the access log."""

import logging

import pytest
import uvicorn
from engine_fakes import backup_zip
from fastapi.testclient import TestClient
from odoo_open_file_upload import issue
from test_bucket_upload import (  # noqa: F401  (fixtures)
    SECRET,
    _no_proxy,
    bucket,
    clean_env,
    client,
    moto_endpoint,
    pipeline,
    run_serve,
)

from odoo_open_migrate.server import bucket_upload
from odoo_open_migrate.server.api import create_app

# -- a stream that ends early --------------------------------------------------------------


class EndsShort:
    """A bucket whose stream ends cleanly before the object's end, `shorts` times."""

    def __init__(self, data: bytes, shorts: int):
        self.data, self.shorts, self.starts = data, shorts, []

    def open_stream(self, key, chunk_size=4, start=0):
        self.starts.append(start)
        end = len(self.data)
        if self.shorts:
            self.shorts -= 1
            end = min(end, start + chunk_size)
        return iter([self.data[p : p + chunk_size] for p in range(start, end, chunk_size)])


def test_a_stream_that_ends_early_goes_on_from_the_offset(tmp_path):
    data = b"0123456789abcdef"
    fake = EndsShort(data, shorts=1)
    bucket_upload.copy_object(fake, "k", tmp_path / "out", len(data))
    assert (tmp_path / "out").read_bytes() == data
    assert fake.starts == [0, 4]


def test_a_stream_that_always_ends_early_is_refused_after_the_retries(tmp_path):
    fake = EndsShort(b"x" * 40, shorts=100)
    with pytest.raises(Exception) as exc:
        bucket_upload.copy_object(fake, "k", tmp_path / "out", 40)
    assert (exc.value.reason, exc.value.status) == ("bucket_unreachable", 502)
    assert exc.value.detail == bucket_upload.INCOMPLETE
    assert len(fake.starts) == 1 + bucket_upload.RETRIES


# -- before a byte is sent -------------------------------------------------------------------


def fill_open_jobs(client, pipeline):
    files = {"file": ("acme.zip", backup_zip(), "application/zip")}
    for _ in range(pipeline.max_open_jobs):
        assert client.post("/api/jobs", files=files).status_code == 201


def test_no_token_while_the_open_jobs_are_full(client, pipeline):
    fill_open_jobs(client, pipeline)
    r = client.post("/api/uploads")
    assert (r.status_code, r.json()["reason"]) == (409, "too_many_jobs")
    r = client.post("/api/uploads/check", json={"size": 10})
    assert (r.status_code, r.json()["reason"]) == (409, "too_many_jobs")
    assert "3 upgrades" in r.json()["detail"]


def test_the_check_takes_a_size_and_says_too_big_and_no_disk(client, pipeline, monkeypatch):
    assert client.post("/api/uploads/check", json={"size": 1000}).json() == {"ok": True}
    r = client.post("/api/uploads/check", json={"size": 21 * 1024**3})
    assert (r.status_code, r.json()["reason"]) == (413, "too_big")
    monkeypatch.setattr(type(pipeline), "disk_free", lambda self: 10)
    r = client.post("/api/uploads/check", json={"size": 1000})
    assert (r.status_code, r.json()["reason"]) == (507, "no_disk")
    for bad in ({}, {"size": "10"}, {"size": -1}, {"size": True}):
        r = client.post("/api/uploads/check", json=bad)
        assert (r.status_code, r.json()["reason"]) == (422, "bad_request")


def test_without_a_bucket_the_check_is_no_bucket(pipeline):
    with TestClient(create_app(pipeline)) as c:
        r = c.post("/api/uploads/check", json={"size": 1})
        assert (r.status_code, r.json()["reason"]) == (404, "no_bucket")


# -- one owner, one budget ---------------------------------------------------------------------


def test_every_token_of_one_person_shares_one_budget(pipeline, bucket, monkeypatch):
    monkeypatch.setattr(bucket_upload, "token_secret", lambda _oidc: SECRET)
    monkeypatch.setattr(bucket_upload, "MAX_BACKUP_BYTES", 1000)
    with TestClient(create_app(pipeline, bucket=bucket)) as c:
        first = c.post("/api/uploads").json()
        second = c.post("/api/uploads").json()
        prefix = bucket_upload.owner_prefix("local")
        assert prefix.startswith("jobs/") and len(prefix) == len("jobs/") + 17
        bucket.put(prefix + "a1/left.zip", b"x" * 600)  # left behind by the first token
        body = {"name": "acme.zip", "type": "application/zip", "size": 600}
        r = c.post(second["endpoint"] + "/put", json=body)
        assert (r.status_code, r.json()["error"]) == (413, "over_budget")
        assert c.post(first["endpoint"] + "/put", json=body).status_code == 413
        assert c.post(second["endpoint"] + "/put", json=body | {"size": 400}).status_code == 200

        other = issue(
            SECRET, owner="bob", prefix=bucket_upload.owner_prefix("bob"),
            max_total_bytes=1000, ttl=60,
        )  # fmt: skip
        assert bucket_upload.owner_prefix("bob") != prefix
        r = c.post(f"/api/uploads/{other}/s3/put", json=body)
        assert r.status_code == 200, r.text


# -- the access log ---------------------------------------------------------------------------


def test_the_access_log_never_shows_an_upload_token(clean_env, tmp_path):
    code, _seen = run_serve(clean_env, ["--fake", "--jobs", str(tmp_path)])
    assert code == 0
    access = logging.getLogger("uvicorn.access")
    assert sum(isinstance(f, bucket_upload.HideUploadTokens) for f in access.filters) == 1
    run_serve(clean_env, ["--fake", "--jobs", str(tmp_path)])
    assert sum(isinstance(f, bucket_upload.HideUploadTokens) for f in access.filters) == 1

    uvicorn.Config(lambda *a: None, log_level="info")  # configures uvicorn's logging again
    assert any(isinstance(f, bucket_upload.HideUploadTokens) for f in access.filters)
    seen = []

    class Keep(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())

    keep = Keep()
    access.addHandler(keep)
    try:
        token = "v1.eyJvIjoibG9jYWwifQ.c2ln"
        args = ("127.0.0.1:5", "POST", f"/api/uploads/{token}/s3/part", "1.1", 200)
        access.info('%s - "%s %s HTTP/%s" %d', *args)
        access.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:5", "GET", "/api/jobs", "1.1", 200)
    finally:
        access.removeHandler(keep)
    assert seen[0].endswith('"POST /api/uploads/<token>/s3/part HTTP/1.1" 200')
    assert token not in seen[0]
    assert "/api/jobs" in seen[1]
