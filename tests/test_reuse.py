"""The last run answers itself as the test run was answered (reusesteps.py), and the code a
person gave as a zip leaves with the handover (codezip.py)."""

# ruff: noqa: F811 (the fixtures of test_links.py)

import errno
import hashlib
import io
import zipfile
from pathlib import Path

import pytest
from engine_fakes import backup_zip, module_zip
from test_identity import tool
from test_links import answer, bob, carol, client, idp, oidc, pipeline  # noqa: F401

import odoo_open_migrate.codezip as codezip_mod
import odoo_open_migrate.server.links as links_mod
from odoo_open_migrate.job import NoJob, PipelineError
from odoo_open_migrate.recipe import Fix


def upload(client, token, name="acme.zip", **manifest):
    r = client.post(
        "/api/jobs",
        files={"file": (name, backup_zip(**manifest))},
        headers={"Authorization": f"Bearer {token}"},
    )
    return r.json()["id"]


def finished(client, pipeline, token):
    """A finished job: one app's code given as a zip, the other left out."""
    auth = {"Authorization": f"Bearer {token}"}
    jid = upload(client, token)
    client.post(f"/api/jobs/{jid}/target", json={"target": "19.0"}, headers=auth)
    zipped = {"file": ("quote.zip", module_zip("x_custom_quote"))}
    url = f"/api/jobs/{jid}/apps"
    assert client.post(f"{url}/x_custom_quote", files=zipped, headers=auth).status_code == 200
    client.post(f"{url}/x_theme", json={"leave_out": True}, headers=auth)
    client.post(f"/api/jobs/{jid}/start", headers=auth)
    assert pipeline.wait(jid).state == "done"
    return jid


# -- the code of a zip ---------------------------------------------------------------------


def test_code_given_as_a_zip_leaves_with_the_handover(client, pipeline, bob):
    jid = finished(client, pipeline, bob)
    folder = pipeline.job_dir(jid) / "code" / "x_custom_quote" / "x_custom_quote"
    (folder / "__pycache__").mkdir()
    (folder / "__pycache__" / "a.pyc").write_bytes(b"compiled")
    apps = answer(tool(client, bob, "migrate_handover", job=jid, mode="live"))["apps"]
    by_name = {a["module"]: a for a in apps}
    assert set(by_name) == {"web_responsive", "x_custom_quote"}
    assert "code" not in by_name["web_responsive"]
    code = by_name["x_custom_quote"]["code"]
    r = client.get(code["url"])  # no bearer, no cookie
    assert (r.status_code, r.headers["cache-control"]) == (200, "no-store")
    assert code["filename"] == "x_custom_quote.zip"
    assert (code["size"], code["sha256"]) == (
        len(r.content),
        hashlib.sha256(r.content).hexdigest(),
    )
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert names == ["x_custom_quote/__manifest__.py"]
    # Asked again it is the same file, so a size and a hash given before still fit.
    again = answer(tool(client, bob, "migrate_handover", job=jid, mode="test"))["apps"]
    assert next(a for a in again if "code" in a)["code"]["sha256"] == code["sha256"]


def test_a_code_link_dies_with_its_job(client, pipeline, bob):
    jid = finished(client, pipeline, bob)
    apps = answer(tool(client, bob, "migrate_handover", job=jid, mode="live"))["apps"]
    url = next(a["code"]["url"] for a in apps if "code" in a)
    pipeline.delete(jid)
    assert client.get(url).json()["reason"] == "no_job"


def test_a_full_disk_while_the_code_is_packed_is_named(client, pipeline, bob, monkeypatch):
    jid = finished(client, pipeline, bob)

    class Full(zipfile.ZipFile):
        def writestr(self, *a, **k):
            raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(codezip_mod.zipfile, "ZipFile", Full)
    with pytest.raises(PipelineError) as exc:
        codezip_mod.pack(pipeline.job_dir(jid), "x_custom_quote")
    assert (exc.value.reason, exc.value.status) == ("no_disk", 507)
    assert not list((pipeline.job_dir(jid) / "code").glob("*.zip"))
    assert not list((pipeline.job_dir(jid) / "code").glob(".*.zip"))


def waiting(client, token):
    jid = upload(client, token)
    auth = {"Authorization": f"Bearer {token}"}
    client.post(f"/api/jobs/{jid}/target", json={"target": "19.0"}, headers=auth)
    return jid


def test_a_link_takes_the_zip_of_one_app_once(client, pipeline, bob, carol):
    jid = waiting(client, bob)
    link = answer(tool(client, bob, "migrate_code_link", job=jid, module="x_theme"))
    assert "x_theme.zip" in link["curl"]
    r = client.put(link["upload_url"], content=module_zip("x_theme"))
    assert (r.status_code, r.json()) == (
        201,
        {"job": jid, "module": "x_theme", "state": r.json()["state"]},
    )
    app = next(a for a in pipeline.store.get(jid).apps if a.module == "x_theme")
    assert (app.state, app.source) == ("found", "zip")
    again = client.put(link["upload_url"], content=module_zip("x_theme"))
    assert (again.status_code, again.json()["reason"]) == (409, "link_used")
    # Another person gets none, and an app that is not there has none.
    for token, module, reason in ((carol, "x_theme", "no_job"), (bob, "nope", "no_such_app")):
        url = f"/api/jobs/{jid}/apps/{module}/link"
        r = client.post(url, headers={"Authorization": f"Bearer {token}"})
        assert (r.status_code, r.json()["reason"]) == (404, reason)
    assert not list(pipeline.job_dir(jid).glob(".upload-*"))


def test_a_code_link_refuses_a_wrong_or_large_zip(client, pipeline, bob, monkeypatch):
    jid = waiting(client, bob)
    auth = {"Authorization": f"Bearer {bob}"}

    def put(body):
        r = client.post(f"/api/jobs/{jid}/apps/x_theme/link", headers=auth)
        assert r.headers["cache-control"] == "no-store"
        r = client.put(r.json()["upload_url"], content=body)
        return r.status_code, r.json()["reason"]

    assert put(module_zip("x_other")) == (422, "module_missing")
    monkeypatch.setattr(links_mod, "CODE_MAX_BYTES", 10)
    assert put(module_zip("x_theme")) == (413, "too_big")
    assert not list(pipeline.job_dir(jid).glob(".upload-*"))


# -- the answers again ---------------------------------------------------------------------


def test_a_newer_backup_is_answered_as_the_test_run_was(client, pipeline, bob):
    first = finished(client, pipeline, bob)
    recipe = pipeline.store.recipe(first)
    last = pipeline.store.get(first).hops[-1]
    yes = recipe.propose(Fix(last, "pre", "sql", "SELECT 1", "A reason."))
    recipe.approve(yes.id)
    recipe.propose(Fix(last, "pre", "sql", "SELECT 2", "Nobody said yes."))
    pipeline.store.save_recipe(first, recipe)
    second = upload(client, bob, "today.zip")
    seen = answer(tool(client, bob, "migrate_reuse", job=second, from_job=first))
    assert (seen["state"], seen["target"]) == ("ready", "19.0")
    assert {a["module"]: (a["state"], a["source"]) for a in seen["apps"]} == {
        "web_responsive": ("found", "oca"),
        "x_custom_quote": ("found", "zip"),
        "x_theme": ("left_out", ""),
    }
    fixes = [(f.kind, f.body, f.approved) for f in pipeline.store.recipe(second).fixes]
    assert sorted(fixes) == [("sql", "SELECT 1", True), ("uninstall", "x_theme", True)]
    said = pipeline.store.get(second).report["approvals"]
    assert [(a["from"], a["door"], a["sub"]) for a in said] == [(first, "mcp", "bob-sub")]
    # Twice is once, and the run needs nobody.
    answer(tool(client, bob, "migrate_reuse", job=second, from_job=first))
    assert len(pipeline.store.recipe(second).fixes) == 2
    pipeline.delete(first)  # its code is a copy
    pipeline.start(second)
    assert pipeline.wait(second).state == "done"


def test_an_app_that_is_new_in_the_backup_is_asked(client, pipeline, bob):
    first = finished(client, pipeline, bob)
    from engine_fakes import MANIFEST

    more = {"modules": MANIFEST["modules"] | {"x_new": "16.0.1.0"}}
    second = upload(client, bob, "today.zip", **more)
    seen = answer(tool(client, bob, "migrate_reuse", job=second, from_job=first))
    assert seen["state"] == "needs_code"
    assert [a["module"] for a in seen["apps"] if a["state"] == "needs_code"] == ["x_new"]


def test_the_answers_of_another_person_or_another_odoo_are_not_given(
    client,
    pipeline,
    bob,
    carol,
):
    first = finished(client, pipeline, bob)
    hers = upload(client, carol)
    for job, earlier in ((hers, first), (first, hers)):
        result = tool(client, carol, "migrate_reuse", job=job, from_job=earlier)
        assert result["isError"] and "no_job" in result["content"][0]["text"]
        r = client.post(
            f"/api/jobs/{job}/reuse",
            json={"from_job": earlier},
            headers={"Authorization": f"Bearer {carol}"},
        )
        assert (r.status_code, r.json()["reason"]) == (404, "no_job")
    other = upload(client, bob, "b.zip", version="17.0", major_version="17.0")
    with pytest.raises(PipelineError) as exc:
        pipeline.reuse(other, first)
    assert exc.value.reason == "other_backup"
    assert pipeline.store.get(other).state == "uploaded"
    with pytest.raises(PipelineError) as exc:
        pipeline.reuse(first, first)
    assert exc.value.reason == "same_job"
    waiting = upload(client, bob, "c.zip")
    with pytest.raises(PipelineError) as exc:
        pipeline.reuse(other, waiting)  # not finished: it has no answers
    assert exc.value.reason == "wrong_state"


def test_the_code_of_a_job_removed_meanwhile_is_no_job(client, pipeline, bob, monkeypatch):
    first = finished(client, pipeline, bob)
    second = upload(client, bob, "today.zip")
    import shutil

    shutil.rmtree(Path(pipeline.job_dir(first)) / "code")
    with pytest.raises(NoJob):
        pipeline.reuse(second, first)
    assert pipeline.store.get(second).state == "needs_code"
