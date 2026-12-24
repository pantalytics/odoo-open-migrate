"""A link that takes the code of one app, when the job or the disk goes away under it."""

# ruff: noqa: F811 (the fixtures of test_links.py)

import errno

import pytest
from engine_fakes import module_zip
from fastapi.testclient import TestClient
from test_identity import tool
from test_links import answer, bob, client, idp, oidc, pipeline  # noqa: F401
from test_reuse import finished, waiting

import odoo_open_migrate.server.api as api_mod
import odoo_open_migrate.server.links as links_mod
from odoo_open_migrate import sources


def link(client, token, jid):
    made = tool(client, token, "migrate_code_link", job=jid, module="x_theme")
    return answer(made)["upload_url"]


def quiet(client):
    """A server error is an answer here, not an exception."""
    return TestClient(client.app, raise_server_exceptions=False)


def test_a_job_removed_while_its_code_comes_in_is_no_job(client, pipeline, bob, monkeypatch):
    jid = waiting(client, bob)
    url = link(client, bob, jid)
    receive = links_mod.receive_body

    async def removed(request, path, *more):
        await receive(request, path, *more)
        pipeline.delete(jid)

    monkeypatch.setattr(links_mod, "receive_body", removed)
    r = quiet(client).put(url, content=module_zip("x_theme"))
    assert (r.status_code, r.json()["reason"]) == (404, "no_job")
    assert not pipeline.job_dir(jid).exists()


@pytest.mark.parametrize("door", ["link", "backup link", "multipart"])
def test_a_disk_that_fills_up_during_an_upload_is_named(client, bob, monkeypatch, door):
    async def full(*_a):
        raise OSError(errno.ENOSPC, "No space left on device")

    jid = waiting(client, bob)
    url = link(client, bob, jid)
    if door == "backup link":
        url = answer(tool(client, bob, "migrate_upload_link"))["upload_url"]
    monkeypatch.setattr(links_mod, "receive_body", full)
    monkeypatch.setattr(api_mod, "receive_file", full)
    if door == "multipart":
        auth = {"Authorization": f"Bearer {bob}"}
        r = quiet(client).post("/api/jobs", files={"file": b"x"}, headers=auth)
    else:
        r = quiet(client).put(url, content=b"x")
    assert (r.status_code, r.json()["reason"]) == (507, "no_disk")


def test_a_full_disk_is_not_called_a_bad_zip(tmp_path, monkeypatch):
    def full(*_a):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(sources, "_extract", full)
    with pytest.raises(OSError) as exc:
        sources.from_zip(tmp_path, sources.App("x_theme", "other"), module_zip("x_theme"), "19.0")
    assert exc.value.errno == errno.ENOSPC


def test_a_link_of_one_kind_opens_nothing_of_the_other(client, pipeline, bob):
    apps = answer(
        tool(client, bob, "migrate_handover", job=finished(client, pipeline, bob), mode="live")
    )["apps"]
    out = next(a["code"]["url"] for a in apps if "code" in a)
    into = link(client, bob, waiting(client, bob))
    for method, url in (
        ("PUT", out.replace("/result/", "/upload/")),
        ("GET", into.replace("/upload/", "/result/")),
        ("GET", out[:-3] + "AAA"),
    ):
        r = client.request(method, url)
        assert (r.status_code, r.json()["reason"]) == (403, "bad_link")
