"""Jobs go 7 days after they were last touched (expiry.py); time injected, no sleeping."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from engine_fakes import backup_zip, install

from odoo_open_migrate.expiry import KEEP_DAYS
from odoo_open_migrate.job import JobStore, NoJob
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner.fake import FakeRunner

NOW = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path, monkeypatch):
    install(monkeypatch)
    return JobStore(tmp_path / "jobs")


def make(store, runner=None):
    return Pipeline(store, runner or FakeRunner(), clock=NOW.timestamp)


def touched(store, job_id, days_ago, **changes):
    """Write the job as if it was last saved `days_ago` days before NOW."""
    path = store.folder(job_id) / "job.json"
    data = json.loads(path.read_text())
    data["updated_at"] = (NOW - timedelta(days=days_ago)).isoformat()
    data.update(changes)
    path.write_text(json.dumps(data))


def uploaded(store):
    return make(store).upload("acme.zip", backup_zip()).id


def test_an_old_job_is_removed_with_its_containers_and_volumes(store):
    jid = uploaded(store)
    (store.folder(jid) / "result-test.zip").write_bytes(b"zip")
    (store.folder(jid) / ".upload-x_theme.zip").write_bytes(b"part")
    touched(store, jid, KEEP_DAYS + 0.1, state="done")
    runner = FakeRunner()
    p = make(store, runner)  # at startup, in _sweep
    assert not store.folder(jid).exists()
    assert ("cleanup",) in runner.calls
    with pytest.raises(NoJob):
        p.store.get(jid)


def test_a_fresh_job_stays_and_an_old_one_goes_on_the_hourly_round(store):
    fresh, old = uploaded(store), uploaded(store)
    p = make(store)
    touched(store, fresh, KEEP_DAYS - 0.1, state="failed")
    touched(store, old, KEEP_DAYS + 1, state="needs_fix")
    assert p.expire() == [old]
    assert store.get(fresh).state == "failed"


def test_a_running_or_checking_job_is_skipped_until_it_stops(store):
    running, check = uploaded(store), uploaded(store)
    p = make(store)
    touched(store, running, 30, state="running")
    touched(store, check, 30, state="uploaded", report={"check": {"busy": True}})
    assert p.expire() == []
    assert store.folder(running).exists() and store.folder(check).exists()
    touched(store, running, 30, state="failed")
    assert p.expire() == [running]


def test_delete_at_is_seven_days_after_the_last_touch(store):
    jid = uploaded(store)
    touched(store, jid, 2, state="done")
    view = make(store).view(jid)
    assert view["delete_at"] == (NOW + timedelta(days=KEEP_DAYS - 2)).isoformat()
    assert view["delete_at"] == "2026-12-27T10:00:00+00:00"


def test_the_thread_stops_when_asked(store):
    stop = make(store).start_expiry(every=3600)
    stop.set()
    assert stop.is_set()
