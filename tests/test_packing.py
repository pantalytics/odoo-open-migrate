"""The two results of a run (runner/packing.py), with docker faked: what makes a test copy
quiet, and that one which is not is never handed out."""

import json
import zipfile

import pytest
from fake_docker import has, sql_of

from odoo_open_migrate.runner import RunError, streams
from odoo_open_migrate.runner.packing import TEST_SQL

COUNTS = {
    "mail_servers": 1,
    "incoming_mail": 1,
    "scheduled_actions": 12,
    "payment_providers": 2,
    "webhooks": 0,
    "waiting_emails": 3,
}
TABLES = "ir_mail_server\nfetchmail_server\nir_cron\npayment_provider\nir_act_server\nmail_mail\n"


def sent(call) -> str:
    return sql_of(call["cmd"], call["input"]) or ""


def on(text, db=None):
    return lambda cmd, inp: text in (sql_of(cmd, inp) or "") and (db is None or db in cmd)


@pytest.fixture
def packs(docker, runner, job, tmp_path, monkeypatch):
    """`packs(still_on, flag)`: both zips made, with what the test copy answers afterwards."""
    monkeypatch.setattr(runner, "manifest", lambda *_a: {"major_version": "19.0"})
    monkeypatch.setattr(runner, "_files_into", lambda _j, zf, _fh: zf.writestr("filestore/a", "a"))

    def dump(cmd, zf, name, _fh, _left):
        zf.writestr(name, f"-- dump of {cmd[-1]}")
        return 0

    monkeypatch.setattr(streams, "dump_into", dump)
    addons = tmp_path / "addons"
    addons.mkdir()

    def make(still_on=None, flag="true", was=""):
        docker.on(on("name = 'base'"), stdout="19.0.1.3\n")
        docker.on(on("relkind = 'r'"), stdout=TABLES)
        docker.on(on("coalesce((SELECT value"), stdout=f"{was}\n")
        docker.on(on("SELECT (SELECT value"), stdout=f"{flag}\n")
        docker.on(on("json_build_object", "work"), stdout=json.dumps(COUNTS))
        docker.on(on("json_build_object", "test"), stdout=json.dumps(still_on or {}))
        live, test = tmp_path / "live.zip", tmp_path / "test.zip"
        return runner.copies(job, live, test, "19.0", [addons]), live, test

    return make


def test_the_test_copy_is_made_quiet_by_odoo_itself_then_by_us(docker, packs):
    said, _live, _test = packs()
    assert said == {"starts": COUNTS, "was_test_copy": False}
    (run,) = docker.odoo_runs()
    cmd = run["cmd"]
    assert "neutralize" in cmd and cmd[cmd.index("-d") + 1] == "test"
    # The customer's and the open apps' own neutralize.sql are found on this path.
    assert any(a.startswith("--addons-path=") and a.endswith("/mnt/addons/0") for a in cmd)
    at = docker.calls.index(run)
    ours = next(i for i, c in enumerate(docker.calls) if sent(c) == TEST_SQL)
    looked = next(
        i
        for i, c in enumerate(docker.calls)
        if "json_build_object" in sent(c) and "test" in c["cmd"]
    )
    assert at < ours < looked
    # Nothing of it touches the database that goes live.
    assert "work" not in docker.calls[ours]["cmd"]


def test_each_zip_holds_its_own_database_and_the_same_files(packs):
    _said, live, test = packs()
    for path, db in ((live, "work"), (test, "test")):
        with zipfile.ZipFile(path) as zf:
            assert zf.testzip() is None
            # The dump first, as Odoo writes its own.
            assert zf.namelist() == ["dump.sql", "filestore/a", "manifest.json"]
            assert zf.read("dump.sql").decode() == f"-- dump of {db}"
    assert not list(live.parent.glob("*.tmp"))


@pytest.mark.parametrize(
    "kind",
    ["incoming_mail", "mail_servers", "scheduled_actions", "payment_providers", "webhooks"],
)
def test_a_test_copy_with_something_still_on_is_not_handed_out(packs, tmp_path, kind):
    with pytest.raises(RunError) as err:
        packs(still_on={kind: 1})
    assert err.value.reason == "test_copy_failed"
    assert kind.replace("_", " ") in str(err.value)
    assert not (tmp_path / "test.zip").exists() and not (tmp_path / "live.zip").exists()


def test_the_look_covers_every_kind_that_starts_by_itself(docker, packs):
    packs()
    look = next(
        sent(c) for c in docker.calls if "json_build_object" in sent(c) and "test" in c["cmd"]
    )
    for table in ("fetchmail_server", "ir_mail_server", "ir_cron", "payment_provider"):
        assert f"FROM {table} WHERE" in look, table
    assert "FROM ir_act_server WHERE" in look


def test_a_test_copy_without_odoos_mark_is_not_handed_out(packs):
    with pytest.raises(RunError) as err:
        packs(flag="")
    assert err.value.reason == "test_copy_failed"


def test_an_odoo_that_cannot_neutralize_stops_the_result(docker, packs):
    docker.on(has("neutralize"), returncode=1)
    with pytest.raises(RunError) as err:
        packs()
    assert err.value.reason == "test_copy_failed"


def test_going_live_keeps_the_mark_only_when_the_backup_had_it(docker, packs):
    deletes = "DELETE FROM ir_config_parameter WHERE key = 'database.is_neutralized'"
    assert packs(was="true")[0]["was_test_copy"] is True
    assert deletes not in [sent(c) for c in docker.calls]


def test_going_live_loses_a_mark_the_backup_did_not_have(docker, packs):
    deletes = "DELETE FROM ir_config_parameter WHERE key = 'database.is_neutralized'"
    assert packs()[0]["was_test_copy"] is False
    assert [c for c in docker.calls if sent(c) == deletes and "work" in c["cmd"]]
